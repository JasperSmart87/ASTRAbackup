"""Social staging package (Wren, 18 Nov 2026): person feelings, group join-in rules, text roster, mood tag.
Runs against any tree on sys.path (ASTRA_ROOT, else the parent of this folder). Needs no live state: people is
faked, every store is a tmp_path file. ASTRA_SOCIAL_BASE (optional) = a folder holding the ORIGINAL spectrum.py
and voice_lean.py, for the "switches off = identical" checks."""
import asyncio, importlib.util, json, os, sys, time, types
from collections import Counter, deque

import pytest

ROOT = os.environ.get("ASTRA_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
SWITCHES = ("ASTRA_PERSON_FEELINGS", "ASTRA_PERSON_FEELINGS_DAYS", "ASTRA_PERSON_FEELINGS_STRANGERS",
            "ASTRA_PERSON_FEELINGS_DISCORD", "ASTRA_JOIN_IN_TEXT", "ASTRA_JOIN_IN_VOICE", "ASTRA_JOIN_IN_GAP_S",
            "ASTRA_JOIN_IN_RECENT_S", "ASTRA_GROUP_ROSTER_TEXT", "ASTRA_MOOD_TAG", "ASTRA_GROUP_ROSTER")
DAY = 86400.0


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    for k in SWITCHES:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ASTRA_PERSON_FEELINGS_FILE", str(tmp_path / "pf.json"))


class FakePeople(types.ModuleType):
    def __init__(self, book, same_as=None, aliases=None):
        super().__init__("people")
        self.book, self.same, self.al = book, same_as or {}, aliases or {}

    def _load(self):
        return self.book

    def resolve(self, name):
        return self.same.get(name, name)

    def aliases_of(self, name):
        return list(self.al.get(name, []))


@pytest.fixture
def book(monkeypatch):
    b = {"Jasper": {"kind": "person"}, "Liam": {"kind": "person"}, "Chrissy": {"kind": "person"},
         "Wren": {"kind": "agent", "person_id": "pid-wren"}, "Easel": {"kind": "system"}}
    fake = FakePeople(b)
    monkeypatch.setitem(sys.modules, "people", fake)
    return fake


def pf():
    import person_feelings
    return person_feelings


def on(monkeypatch, name="ASTRA_PERSON_FEELINGS"):
    monkeypatch.setenv(name, "1")


# ------------------------------------------------------------------ person feelings
def test_off_records_and_reads_nothing(book, tmp_path):
    p = pf()
    assert p.record("Liam", [("joy", 0.6)], 1000.0) is False
    assert not (tmp_path / "pf.json").exists()
    assert p.summary_word("Liam") == ""


def test_slow_decay_seven_days_and_no_text(book, monkeypatch, tmp_path):
    on(monkeypatch)
    p = pf()
    t0 = 1_700_000_000.0
    assert p.record("Liam", [("joy", 0.8), ("neutral", 0.9)], t0, sender="astra")
    one_week = p.recall("Liam", now=t0 + 7 * DAY)
    assert one_week["mine"][0]["feeling"] == "joy"
    raw = json.loads((tmp_path / "pf.json").read_text())
    s0 = raw["people"]["name:liam"]["mine"]["joy"]["strength"]
    assert abs(p._decay(raw["people"]["name:liam"]["mine"]["joy"], t0 + 7 * DAY, p.half_life_s()) - s0 / 2) < 1e-6
    assert "neutral" not in raw["people"]["name:liam"]["mine"]          # a baseline, not a feeling
    assert p.recall("Liam", now=t0 + 60 * DAY)["mine"] == []            # faded below the floor
    assert "hello" not in json.dumps(raw)                               # no message text is ever passed in


def test_days_setting_changes_the_half_life(book, monkeypatch):
    on(monkeypatch)
    monkeypatch.setenv("ASTRA_PERSON_FEELINGS_DAYS", "14")
    assert pf().half_life_s() == 14 * DAY


def test_mine_and_theirs_are_kept_apart(book, monkeypatch):
    on(monkeypatch)
    p = pf()
    p.record("Liam", [("caring", 0.5)], 100.0, sender="astra")
    p.record("Liam", [("anger", 0.5)], 100.0, sender="user")
    r = p.recall("Liam", now=100.0)
    assert [m["feeling"] for m in r["mine"]] == ["caring"] and [m["feeling"] for m in r["theirs"]] == ["anger"]
    assert r["summary_word"] == "caring"


def test_person_id_keys_and_rename_or_alias_keeps_one_person(book, monkeypatch):
    on(monkeypatch)
    p = pf()
    p.record("Wren", [("curiosity", 0.7)], 100.0, sender="astra")
    assert "pid:pid-wren" in json.load(open(p.store_path()))["people"]
    p.record("Chrissy", [("joy", 0.6)], 100.0, sender="astra")           # filed under her main name
    book.book["Chris"] = {"kind": "person", "same_as": "Chrissy"}
    book.same["Chris"] = "Chrissy"
    book.al["Chrissy"] = ["Chris"]
    assert p.recall("Chris", now=100.0)["mine"][0]["feeling"] == "joy"   # an alias finds the same person


def test_rename_after_recording_is_merged_on_read(book, monkeypatch):
    on(monkeypatch)
    p = pf()
    p.record("Liam", [("joy", 0.6)], 100.0, sender="astra")
    book.book["Liam Smith"] = {"kind": "person"}                         # renamed: new main name, old kept as alias
    book.same["Liam"] = "Liam Smith"
    book.al["Liam Smith"] = ["Liam"]
    p.record("Liam Smith", [("joy", 0.2)], 100.0, sender="astra")
    top = p.recall("Liam Smith", now=100.0)["mine"]
    assert len(top) == 1 and top[0]["feeling"] == "joy"
    raw = json.load(open(p.store_path()))["people"]
    assert len(raw) == 1                                                  # carried on under the older filing


def test_strangers_system_and_paused_are_not_recorded(book, monkeypatch):
    on(monkeypatch)
    p = pf()
    assert p.record("Nobody", [("joy", 0.5)], 1.0) is False
    assert p.record("Easel", [("joy", 0.5)], 1.0) is False
    assert "not in my people book" in p.recall("Nobody")["fact"]
    monkeypatch.setenv("ASTRA_PERSON_FEELINGS_STRANGERS", "1")
    assert p.record("Nobody", [("joy", 0.5)], 1.0) is True
    p.set_paused("Liam", True)
    assert p.record("Liam", [("joy", 0.5)], 1.0) is False
    assert p.recall("Liam")["paused"] is True
    p.set_paused("Liam", False)
    assert p.record("Liam", [("joy", 0.5)], 1.0) is True


def test_forget_clears_one_person_and_keeps_the_pause(book, monkeypatch):
    on(monkeypatch)
    p = pf()
    p.record("Liam", [("joy", 0.5)], 1.0)
    p.record("Chrissy", [("joy", 0.5)], 1.0)
    p.set_paused("Liam", True)
    p.forget("Liam")
    assert p.recall("Liam")["recorded"] is False
    assert p.recall("Chrissy", now=1.0)["recorded"] is True
    assert p.names_recorded()["paused"] == ["Liam"]


def test_tool_detail_is_private_to_her(book, monkeypatch):
    on(monkeypatch)
    p = pf()
    p.record("Liam", [("joy", 0.5)], time.time(), sender="astra")
    own = p.tool({"action": "recall", "who": "Liam"}, speaker="")
    assert own["mine"] and "%" in own["fact"]
    other = p.tool({"action": "recall", "who": "Liam"}, speaker="Chrissy")      # a third person is here
    assert "mine" not in other and "%" not in other["fact"] and other["summary_word"] == "joy"
    same = p.tool({"action": "recall", "who": "Liam"}, speaker="Liam")           # the person it is about
    assert same["mine"]
    assert "private" in p.tool({"action": "forget", "who": "Liam"}, speaker="Chrissy")["fact"] or \
        "for me" in p.tool({"action": "forget", "who": "Liam"}, speaker="Chrissy")["fact"]
    assert p.recall("Liam")["recorded"]                                          # the third person changed nothing
    assert "keep whom" in p.tool({"action": "list"}, speaker="Chrissy")["fact"]
    assert "Liam" in p.tool({"action": "list"}, speaker="")["fact"]
    with pytest.raises(ValueError):
        p.tool({"action": "recall"}, speaker="")
    with pytest.raises(ValueError):
        p.tool({"action": "recall", "who": "Liam", "x": 1})


def _store(tmp_path, mod=None):
    sp = mod or __import__("spectrum")
    return sp.SpectrumStore(directory=tmp_path / "sp", embedder=None, now_fn=lambda: 2000.0)


def test_spectrum_social_turn_reaches_the_person_record_private_never(book, monkeypatch, tmp_path):
    on(monkeypatch)
    sp = __import__("spectrum")
    st = _store(tmp_path)
    st.add_emotions([("joy", 0.7)], speaker="Liam", sender="astra", text="so glad you came", at=2000.0)
    assert pf().recall("Liam", now=2000.0)["mine"][0]["feeling"] == "joy"
    st.add_emotions([("grief", 0.9)], speaker="Liam", sender="astra", text="my diary", at=2000.0, source=sp.SOURCE_PRIVATE)
    labels = [m["feeling"] for m in pf().recall("Liam", now=2000.0)["mine"]]
    assert "grief" not in labels
    assert "grief" not in (sp.share_moods_line(st, now=2000.0, share=True) or "")
    assert "joy" in (sp.share_moods_line(st, now=2000.0, share=True) or "")


def test_spectrum_state_identical_with_the_switch_off(book, monkeypatch, tmp_path):
    base_dir = os.environ.get("ASTRA_SOCIAL_BASE")
    if not base_dir:
        pytest.skip("ASTRA_SOCIAL_BASE not set")
    spec = importlib.util.spec_from_file_location("spectrum_base", os.path.join(base_dir, "spectrum.py"))
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    new = __import__("spectrum")
    states = []
    for mod, name in ((base, "a"), (new, "b")):
        st = mod.SpectrumStore(directory=tmp_path / name, embedder=None, now_fn=lambda: 5000.0)
        st.add_emotions([("joy", 0.7), ("caring", 0.3)], speaker="Liam", sender="astra", text="hi", at=5000.0, conversation="c1")
        st.add_emotions([("anger", 0.4)], speaker="Liam", sender="user", text="no", at=5001.0)
        st.add_emotions([("grief", 0.4)], speaker="x", sender="astra", text="p", at=5002.0, source="private")
        s = dict(st.state)
        s.pop("updated", None)
        states.append(json.dumps(s, sort_keys=True))
    assert states[0] == states[1]
    assert not (tmp_path / "pf.json").exists()


# ------------------------------------------------------------------ group social
def gs():
    import group_social
    return group_social


@pytest.mark.parametrize("text,want", [
    ("Help!", "call_for_help"), ("please help me", "call_for_help"), ("I need help", "call_for_help"),
    ("Someone help", "call_for_help"),
    ("I need help with my homework, can anyone explain fractions", ""),
    ("help me understand why the sky is blue?", ""),
    ("Does anyone know a good recipe for dumplings?", "open_question"),
    ("what do you all think about the new update?", "open_question"),
    ("any ideas for tonight?", "open_question"), ("any ideas?", ""),   # too short to be an open question
    ("What time is it?", ""), ("Liam, did you see this?", ""), ("anyone", ""),
    ("I feel awful and nobody cares", ""), ("", ""),
])
def test_classify_is_narrow(text, want):
    assert gs().classify(text) == want


def test_silence_token():
    g = gs()
    for s in ("", "  ", "[stay quiet]", "[Stay quiet].", "stay quiet", "Staying silent", "[silence]", "[no reply]"):
        assert g.is_silence(s), s
    for s in ("I will stay quiet about that, but here is why", "Hello", "[mood]"):
        assert not g.is_silence(s), s


def test_gate_cap_and_recency():
    g = gs()
    now = [10_000.0]
    gate = g.Gate(lambda: now[0])
    assert gate.check("c", "open_question", 9_500.0)
    assert not gate.check("c", "open_question", 0.0)         # she was not in the conversation
    assert not gate.check("c", "open_question", 8_000.0)     # ... not recently (900 s)
    assert gate.check("c", "call_for_help", 0.0)             # help needs no recency
    gate.note("c")
    now[0] += 599
    assert not gate.check("c", "call_for_help", 0.0)         # once per ten minutes per channel
    assert gate.check("other", "call_for_help", 0.0)
    now[0] += 2
    assert gate.check("c", "open_question", now[0] - 10)
    assert not gate.check("c", "banana", now[0])


def test_decide_row_never_for_bots_dms_own_or_aimed_elsewhere():
    g = gs()
    gate = g.Gate(lambda: 1000.0)
    base = {"text": "does anyone know how to fix this?", "channel_id": "7", "author_id": "42", "ts": 990.0}
    assert g.decide_row(base, last_spoke=900.0, gate=gate) == "open_question"
    for extra in ({"is_bot": True}, {"is_dm": True}, {"mentions": ["Liam"]}, {"reply_to_author": "Sam"},
                  {"author_id": "99"}):
        assert g.decide_row(dict(base, **extra), last_spoke=900.0, gate=gate, me_id="99") == "", extra
    assert g.decide_row(dict(base, reply_to_author="me"), last_spoke=900.0, gate=gate) == "open_question"


def test_join_note_only_for_join_reasons():
    g = gs()
    assert g.join_note("open_question") and g.SILENCE_TOKEN in g.join_note("call_for_help", "voice")
    assert g.join_note("") == "" and g.join_note("name") == ""


def test_mood_tag():
    g = gs()
    assert g.apply_mood_tag("Glad you asked. [mood]", "curiosity") == "Glad you asked. (curiosity)"
    assert g.apply_mood_tag("Glad you asked. [mood]", "") == "Glad you asked."
    assert g.apply_mood_tag("[mood] odd place, fine", "joy") == "odd place, fine"
    assert g.apply_mood_tag("No tag here.", "joy") == "No tag here."


def test_current_mood_word_is_social_only(tmp_path, monkeypatch):
    sp = __import__("spectrum")
    st = _store(tmp_path)
    st.add_emotions([("grief", 0.9)], speaker="", sender="astra", text="d", at=2000.0, source=sp.SOURCE_PRIVATE)
    st.add_emotions([("joy", 0.3)], speaker="Liam", sender="astra", text="s", at=2000.0)
    monkeypatch.setattr(sp, "get_store", lambda: st)
    assert gs().current_mood_word(now=2000.0) == "joy"


def test_roster_fact_and_aim():
    g = gs()
    rows = [{"channel_id": "7", "ts": 4900.0, "author": "Liam"}, {"channel_id": "7", "ts": 4950.0, "author": "Sam"},
            {"channel_id": "8", "ts": 4950.0, "author": "Other"}, {"channel_id": "7", "ts": 1.0, "author": "Old"},
            {"channel_id": "7", "ts": 4960.0, "author": "Bot", "is_bot": True}]
    label = lambda r: r.get("author", "")
    out = g.roster_fact(rows, {"channel_id": "7", "author": "Jo"}, label, "Sam", 5000.0)
    assert "Liam, Sam, Jo" in out and "aimed at: Sam" in out and "Other" not in out and "Old" not in out and "Bot" not in out
    assert g.aim_of({}, "name", {}) == "me"
    assert g.aim_of({"mentions": ["Liam"]}, "", {}) == "Liam"
    assert g.aim_of({"reply_to": "5"}, "", {"5": "Sam"}) == "Sam"
    assert g.aim_of({"text": "hi"}, "", {}) == "the room"
    assert g.aim_of({"reply_to_author": "x"}, "", {}) == "unclear"


# ------------------------------------------------------------------ text bridge
def _bridge(monkeypatch):
    import astra_discord as bridge
    import discord_state as ds
    return bridge, ds


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def _inbound(monkeypatch, clock, spoke_at):
    bridge, ds = _bridge(monkeypatch)
    sent = []
    ib = bridge.Inbound(bridge.Settings(nudge=False), post=lambda r: sent.append(r) or {"answered": True},
                        ask=lambda: {"what": "nothing new"}, answered=lambda: set(), mine=lambda: set(),
                        clock=clock, sleep=lambda s: None, log=lambda m: None, post_cap=lambda: False)
    ib.me_id = "99"
    inbox = [{"id": "10", "channel_id": "777", "author_id": "42", "ts": spoke_at - 5, "text": "hello Astra"}]
    outbox = [{"oid": "o1", "kind": "reply", "target": "10", "ts": spoke_at, "status": "sent"}]
    monkeypatch.setattr(ds, "inbox", lambda *a, **k: inbox)
    monkeypatch.setattr(ds, "outbox", lambda *a, **k: outbox)
    return ib, sent


def _row(i, text, clock, **kw):
    r = {"id": "3000%05d" % i, "channel": "general", "channel_id": "777", "author_id": "43", "author": "Sam",
         "text": text, "ts": clock.t - 3, "reply_to": "", "reply_to_author": "", "mentions": [], "mentions_me": False,
         "is_dm": False, "is_bot": False}
    r.update(kw)
    return r


def test_text_unaddressed_open_question_is_dropped_by_default(monkeypatch):
    clk = Clock()
    ib, sent = _inbound(monkeypatch, clk, clk.t - 120)
    assert ib.consider(_row(1, "does anyone know how to fix this?", clk)) == "unaddressed"
    assert ib.pending_ids() == []


def test_text_join_in_is_conservative(monkeypatch):
    monkeypatch.setenv("ASTRA_JOIN_IN_TEXT", "1")
    clk = Clock()
    ib, sent = _inbound(monkeypatch, clk, clk.t - 120)
    assert ib.consider(_row(1, "does anyone know how to fix this?", clk)) == "queued"
    assert ib._pending[0].row.get("join_in") == "open_question" and ib._pending[0].why.startswith("join_in")
    assert ib.consider(_row(2, "anyone got any ideas for this?", clk)) == "unaddressed"      # ten-minute cap
    clk.t += 601
    assert ib.consider(_row(3, "what is the time", clk)) == "unaddressed"                    # not a room question
    assert ib.consider(_row(4, "does anyone know, Liam?", clk, mentions=["Liam"])) == "unaddressed"
    assert ib.consider(_row(5, "does anyone know how to fix this?", clk, is_bot=True)) == "bot"
    assert ib.consider(_row(6, "Astra, does anyone know?", clk)) == "queued"               # addressed: the old path


def test_text_join_in_needs_her_recent_presence_and_a_fresh_line(monkeypatch):
    monkeypatch.setenv("ASTRA_JOIN_IN_TEXT", "1")
    clk = Clock()
    ib, _ = _inbound(monkeypatch, clk, clk.t - 5000)                 # she last spoke there long ago
    assert ib.consider(_row(1, "does anyone know how to fix this?", clk)) == "unaddressed"
    assert ib.consider(_row(2, "Help!", clk)) == "queued"            # a direct call for help needs no recency
    ib2, _ = _inbound(monkeypatch, clk, clk.t - 60)
    assert ib2.consider(_row(3, "does anyone know how to fix this?", clk, ts=clk.t - 3600)) == "unaddressed"


def test_post_body_carries_join_in_only_when_set(monkeypatch):
    bridge, ds = _bridge(monkeypatch)
    seen = []
    import urllib.request
    monkeypatch.setattr(ds, "row_context", lambda r: {"kind": "discord"})

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"{}"
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: seen.append(json.loads(req.data)) or R())
    r = {"id": "1", "channel": "g", "channel_id": "2", "author": "S", "author_id": "3", "text": "hi", "is_dm": False}
    bridge.post_inbound(r)
    bridge.post_inbound(dict(r, join_in="open_question"))
    assert "join_in" not in seen[0] and seen[1]["join_in"] == "open_question"


# ------------------------------------------------------------------ voice
def test_voice_lean_unchanged_with_switch_off_and_marks_join_in_when_on(monkeypatch):
    import voice_lean
    monkeypatch.setenv("ASTRA_GROUP_ROSTER", "1")
    v = {"speaker_display": "Sam", "roster": ["Sam", "Liam"], "said_reason": "join_in_open_question",
         "call_lines": [{"who": "him", "name": "Sam", "text": "anyone know?"}]}
    assert voice_lean.join_reason(v) == ""
    off = voice_lean.group_line(v)
    assert "said to me" in off
    base_dir = os.environ.get("ASTRA_SOCIAL_BASE")
    if base_dir:
        spec = importlib.util.spec_from_file_location("voice_lean_base", os.path.join(base_dir, "voice_lean.py"))
        base = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(base)
        for reason in ("join_in_open_question", "name_in_first_words", "", "attention_window"):
            vv = dict(v, said_reason=reason)
            assert voice_lean.group_line(vv) == base.group_line(vv), reason
    monkeypatch.setenv("ASTRA_JOIN_IN_VOICE", "1")
    assert voice_lean.join_reason(v) == "open_question"
    on_line = voice_lean.group_line(v)
    assert "not to me in particular" in on_line and "asked everyone" in on_line
    assert "[stay quiet]" in voice_lean.GROUP_DIRECTIVE_JOIN


def _rt(monkeypatch):
    fake = types.ModuleType("astra_discord")
    fake._log = lambda m: None
    monkeypatch.setitem(sys.modules, "astra_discord", fake)
    pytest.importorskip("discord")
    try:
        from astra_voice import runtime
    except (ImportError, RuntimeError) as exc:      # the voice runtime needs the voice venv (pynacl)
        pytest.skip("astra_voice.runtime needs the voice venv: %s" % exc)
    rt = object.__new__(runtime.VoiceRuntime)
    rt._queue = asyncio.Queue(maxsize=8)
    rt._queued_by_speaker = Counter()
    rt.counters = Counter()
    rt.log = None
    rt.epoch = 3
    rt._attention, rt._asked_at, rt._last_ask = {}, {}, 0.0
    rt._recent_call = deque(maxlen=6)
    rt.vc = types.SimpleNamespace(channel=types.SimpleNamespace(id=555))
    return runtime, rt


def _vrow(text, who=None, conf=0.0, reason="unclear", seq=1):
    return {"user_id": 7, "name": "Morgan", "seq": seq, "text": text,
            "said_to": {"who": who, "confidence": conf, "reason": reason}}


def test_voice_join_in_off_by_default_then_conservative(monkeypatch):
    q = "Does anyone know how to fix this?"
    said = {"who": None, "confidence": 0.0, "reason": "unclear"}
    runtime, rt = _rt(monkeypatch)
    assert rt._address_fallback(_vrow(q), said) is None                       # off: dropped (or asked), as before
    monkeypatch.setenv("ASTRA_JOIN_IN_VOICE", "1")
    runtime, rt = _rt(monkeypatch)                                            # a fresh call: no attention window yet
    assert rt._address_fallback(_vrow(q), said) is None                       # on, but she has not spoken yet
    runtime, rt = _rt(monkeypatch)
    rt._join_last_her = runtime.time.monotonic() - 30
    out = rt._address_fallback(_vrow(q), said)
    assert out["said_to"] == {"who": "astra", "confidence": 0.6, "reason": "join_in_open_question"}
    assert rt._address_fallback(_vrow("Anyone know how to fix this?", seq=2), said) is None   # ten-minute cap
    aimed = {"who": "760197816001364008", "confidence": 0.8, "reason": "name_in_first_words"}
    runtime, rt2 = _rt(monkeypatch)
    rt2._join_last_her = runtime.time.monotonic() - 30
    assert rt2._address_fallback(_vrow("Liam, does anyone know?", "760197816001364008", 0.8, "name_in_first_words"), aimed) is None


def test_voice_join_in_call_for_help_and_no_attention_renewal(monkeypatch):
    monkeypatch.setenv("ASTRA_JOIN_IN_VOICE", "1")
    runtime, rt = _rt(monkeypatch)
    out = rt._address_fallback(_vrow("Help!"), {"who": None, "confidence": 0.0, "reason": "unclear"})
    assert out["said_to"]["reason"] == "join_in_call_for_help"
    assert rt._attention == {}


def test_voice_api_silence_is_not_spoken():
    src = open(os.path.join(ROOT, "discord_voice_api.py"), encoding="utf-8").read()
    assert "join_in_voice_on()" in src and "is_silence(reply)" in src
