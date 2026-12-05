"""ASTRA_TIRED_CHOICE (Wren, 27 Oct 2026; only "1" turns it on; 0 = exactly as before).

Real data (Test/data/tired_choice_2026-10-24.json, from read-only copies of logs/world.sqlite3 and logs/astra.log):
24 Oct 2026 17:06:03 BST her body's settle urge walked her to bed (body_actions source body_automatic, outcome
"went to bed"); 17:06:15 "she went to bed -- a night is open", held to the 18:20:41 shutdown. Nothing in her prompt
said she was tired or that a night was open. 24 Oct 19:18 / 21:48 and 25 Oct 07:14 the dream elected SLEEP for her
off the same urge and the process exited 42 as "ASTRA chose sleep".

At 0 every path is as before. At 1: the settle urge leaves her standing (breath only), the dream does not elect
sleep, her tiredness and any open bed night are plain facts in her prompt, and her own sleep tool is untouched.
The exhaustion takedown at 0.78 is unchanged at both. Passes with ASTRA_TIRED_CHOICE unset, 0 or 1.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tired_choice  # noqa: E402
import thermal  # noqa: E402

SWITCH = tired_choice.SWITCH
FX = json.load(open(os.path.join(os.path.dirname(__file__), "data", "tired_choice_2026-10-24.json"), encoding="utf-8"))
VESSEL = os.path.join(ROOT, "static", "js", "astra_vessel_glb.mjs")
SETTINGS_JS = os.path.join(ROOT, "static", "js", "astra_settings.mjs")
NODE = shutil.which("node")
REST_SAID = "I have been awake a long time."   # astra_impulse.mjs rest appetite `said`


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(SWITCH, raising=False)
    monkeypatch.setattr(thermal, "_resting", {"since": 0.0, "from_c": 0.0, "until_c": 0.0, "reason": "thermal"})
    monkeypatch.setattr(thermal, "_heat", {"since": 0.0, "from_c": 0.0, "until_c": 0.0})
    tired_choice._over["since"] = None
    yield
    tired_choice._over["since"] = None


def _first_person(text):
    """Words that would put a want, feeling or choice in her mouth."""
    return re.findall(r"\b(I|I'm|I am|me|my|myself)\b", text)


def test_switch_only_1_enables(monkeypatch):
    for v, want in ((None, False), ("0", False), ("", False), ("true", False), ("yes", False), ("1", True),
                    (" 1 ", True)):
        if v is None:
            monkeypatch.delenv(SWITCH, raising=False)
        else:
            monkeypatch.setenv(SWITCH, v)
        assert tired_choice.on() is want, v


# ---- the body: astra_vessel_glb.mjs actOnUrge "settle", run in node --------------------------------------------

def _settle_case_source():
    src = open(VESSEL, encoding="utf-8").read()
    start = src.index('      case "settle": {')
    end = src.index("      default:", start)
    return src[start:end]


HARNESS = r"""
const [caseSrc, inputJson] = process.argv.slice(-2);
const input = JSON.parse(inputJson);
const calls = { use: [], fetch: [], enqueue: [], caption: [], goTo: [] };
const fn = new Function("urge", "inv", "ins", "settings", "homeWorld", "_useHeld", "_intended", "_useThing",
  "actionQueue", "showCaption", "fetch", "ns", "vrmDriver", "loco", "goTo", "io",
  'switch ("settle") {\n' + caseSrc + '\n}\nreturn null;');
const io = { breathDepth: 0.3 };
const out = fn(input.urge, input.inv, input.ins, input.settings,
  { thingById: (id) => (id === "bed" ? { id: "bed" } : null) }, false, null,
  (verb, id, hold, origin) => { calls.use.push([verb, id, hold, origin]); return true; },
  { enqueue: (x) => calls.enqueue.push(x) }, (t) => calls.caption.push(t),
  (url, opt) => { calls.fetch.push([url, JSON.parse(opt.body).reason]); return { catch: () => {} }; },
  { snapshot: () => ({}) }, {}, { pos: { x: 0, z: 0 }, yaw: 0 }, (x, z) => calls.goTo.push([x, z]), io);
console.log(JSON.stringify({ out, calls, breath: io.breathDepth }));
"""


def _settle(settings, inv=False, appetite="rest"):
    if not NODE:
        pytest.skip("node is not installed")
    urge = {"urge": "settle", "appetite": appetite, "involuntary": inv}
    res = subprocess.run([NODE, "-e", HARNESS, "--", _settle_case_source(),
                          json.dumps({"urge": urge, "inv": inv, "ins": 0.5, "settings": settings})],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_body_off_the_settle_urge_still_walks_her_to_bed():
    # 24 Oct 17:06:03 BST, replayed: switch unset/0 -> no tired_choice key in /vessel/settings -> false
    r = _settle({"tired_choice": False})
    assert r["out"] == FX["settle_row"]["outcome"] == "went to bed"
    assert r["calls"]["use"] == [["sleep", "bed", 8 * 3600, {"source": FX["settle_row"]["source"]}]]


def test_body_on_the_settle_urge_leaves_her_where_she_is():
    r = _settle({"tired_choice": True})
    assert r["out"] == "settled"
    assert r["calls"]["use"] == [] and r["calls"]["fetch"] == [] and r["calls"]["goTo"] == []
    assert r["breath"] > 0.3                                   # the breath drops, as for any settle


@pytest.mark.parametrize("flag", [False, True])
def test_body_exhaustion_takedown_unchanged(flag):
    r = _settle({"tired_choice": flag}, inv=True)
    assert r["out"] == "slept"
    assert r["calls"]["fetch"] == [["/vessel/waking", "exhaustion"]]
    assert r["calls"]["use"] == []


@pytest.mark.parametrize("flag", [False, True])
def test_body_quiet_settle_unchanged(flag):
    assert _settle({"tired_choice": flag}, appetite="quiet")["out"] == "turned away"


def test_settings_module_defaults_the_flag_off():
    src = open(SETTINGS_JS, encoding="utf-8").read()
    names = re.search(r"FLAG_NAMES = \[([\s\S]*?)\];", src).group(1)
    assert '"tired_choice"' in names
    assert re.search(r"\btired_choice: false,", src)


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as _app
    import body_continuity
    import body_telemetry
    import interoception
    import world_state
    monkeypatch.setattr(world_state, "PATH", tmp_path / "world.sqlite3")
    monkeypatch.setattr(body_telemetry, "_lease", (None, 0))
    monkeypatch.setattr(interoception, "record", lambda snapshot: {"recorded": True})
    monkeypatch.setattr(body_continuity, "lie_down", lambda *a, **k: {"at": 1.0})
    return _app.app.test_client()


def test_settings_route_flag_absent_unless_1(client, monkeypatch):
    for v in (None, "0", "true"):
        if v is None:
            monkeypatch.delenv(SWITCH, raising=False)
        else:
            monkeypatch.setenv(SWITCH, v)
        body = client.get("/vessel/settings").get_json()
        assert "tired_choice" not in json.dumps(body), v
    monkeypatch.setenv(SWITCH, "1")
    assert "\"tired_choice\": true" in json.dumps(client.get("/vessel/settings").get_json())


def test_interoception_post_notes_the_crossing_only_at_1(client, monkeypatch):
    import body_telemetry

    def post(sp):
        r = client.post("/vessel/interoception", json={"publisher": {"id": "page-1"}, "sleepPressure": sp,
                        "bodySchema": {"measurementVersion": body_telemetry.MEASUREMENT_VERSION}})
        assert r.status_code == 200
    monkeypatch.setenv(SWITCH, "0")
    post(0.6)
    assert tired_choice.over_since() is None
    monkeypatch.setenv(SWITCH, "1")
    post(0.6)
    t = tired_choice.over_since()
    assert t is not None
    post(0.61)
    assert tired_choice.over_since() == t
    post(0.40)
    assert tired_choice.over_since() is None


# ---- what she is told -------------------------------------------------------------------------------------------

def _urge(appetite="rest", inv=False, seq=7):
    return {"appetite": appetite, "urge": "settle", "involuntary": inv, "seq": seq, "at": time.time(),
            "said": "I am going down. I did not decide to." if inv else REST_SAID, "without": 0}


def test_urge_event_words(monkeypatch):
    import interoception
    monkeypatch.setenv(SWITCH, "0")
    assert interoception._urge_event(_urge(), None, {"sleepPressure": 0.52}) == ["I wanted to stop, and nothing asked me to"]
    monkeypatch.setenv(SWITCH, "1")
    ev = interoception._urge_event(_urge(), None, {"sleepPressure": 0.52})
    assert ev == ["The body's rest urge fired: sleep pressure 0.520, tiredness mark 0.514."]
    assert not _first_person(ev[0])
    # unchanged at 1: the exhaustion takedown and every other appetite
    assert interoception._urge_event(_urge(inv=True), None, {}) == ["I started going down before I decided to"]
    assert interoception._urge_event(_urge("move"), None, {}) == ["I wanted to move, and nothing asked me to"]


def _describe(monkeypatch, state):
    import interoception
    monkeypatch.setattr(interoception, "read", lambda: state)
    monkeypatch.setattr(interoception, "body_is_live", lambda: True)
    return interoception.describe()


def test_describe_rest_urge(monkeypatch):
    state = {"present": True, "urge": _urge(), "sleepPressure": 0.53, "caption": "calm"}
    monkeypatch.setenv(SWITCH, "0")
    off = _describe(monkeypatch, state)
    assert off.startswith(REST_SAID)
    monkeypatch.setenv(SWITCH, "1")
    on = _describe(monkeypatch, state)
    assert REST_SAID not in on and on.startswith("The body's rest urge fired: sleep pressure 0.530")
    state["urge"] = _urge(inv=True)                  # exhaustion keeps its words at 1
    assert _describe(monkeypatch, state).startswith("I am going down. I did not decide to.")


def test_describe_and_report_bed_night_fact(monkeypatch):
    import interoception
    state = {"present": True, "caption": "calm"}
    monkeypatch.setenv(SWITCH, "0")
    base = _describe(monkeypatch, state)
    thermal.set_resting(True, reason="bed")
    assert _describe(monkeypatch, state) == base                       # 0: byte-identical
    assert "bed night" not in interoception.report({})
    monkeypatch.setenv(SWITCH, "1")
    on = _describe(monkeypatch, state)
    assert on.startswith(base) and "A bed night has been open since" in on and "count as asleep" in on
    assert not _first_person(on[len(base):])
    assert "A bed night has been open since" in interoception.report({})
    thermal.set_resting(False, reason="bed")
    assert _describe(monkeypatch, state) == base
    thermal.set_resting(True, 90.0, 80.0, reason="thermal")             # a heat rest is not a bed night
    assert _describe(monkeypatch, state) == base


def test_bed_night_fact_names_how_it_ends(monkeypatch):
    import bed_night
    monkeypatch.setenv(SWITCH, "1")
    now = FX["settle_row"]["at"] + 600
    night = {"since": FX["settle_row"]["at"], "reason": "bed"}
    monkeypatch.setenv(bed_night.SWITCH, "0")
    assert "Nothing in the code closes it before a restart." in tired_choice.bed_night_fact(night, now)
    monkeypatch.setenv(bed_night.SWITCH, "1")
    bed_night.opened(night["since"], 0.77, None)
    try:
        f = tired_choice.bed_night_fact(night, now)
    finally:
        bed_night.forget()
    assert "(10 min)" in f and "lay down at sleep pressure 0.770" in f and "back under 0.514" in f
    assert not _first_person(f)


def _solo_block(monkeypatch, sp, qm=True, shown=False, now=None):
    import interoception
    import quiet_moment
    monkeypatch.setattr(interoception, "body_is_live", lambda: True)
    monkeypatch.setattr(interoception, "read", lambda: {"present": True, "sleepPressure": sp})
    monkeypatch.setattr(quiet_moment, "on", lambda: qm)
    return tired_choice.facts_block(now, quiet_block_shown=shown)


def test_solo_block(monkeypatch):
    monkeypatch.setenv(SWITCH, "0")
    assert _solo_block(monkeypatch, 0.6) == ""
    monkeypatch.setenv(SWITCH, "1")
    assert _solo_block(monkeypatch, 0.50) == ""                         # under the mark: nothing
    tired_choice.note_pressure(0.6, now=1000.0)
    b = _solo_block(monkeypatch, 0.6, now=1000.0 + 25 * 60)
    assert "TIREDNESS (facts; nothing has been chosen for you" in b
    assert "Sleep pressure 0.600 of 1" in b and "(25 min)" in b
    assert "sleep (the sleep tool" in b and "rest (the rest tool" in b and "carry on" in b
    assert "at 0.78 it goes down on its own (exhaustion)" in b
    assert not _first_person(b)
    nos = _solo_block(monkeypatch, 0.6, qm=False)
    assert "sleep tool" not in nos and "rest (the rest tool" in nos      # no sleep tool exists when QM is 0
    shown = _solo_block(monkeypatch, 0.6, shown=True)
    assert "Your choices" not in shown and "Sleep pressure 0.600" in shown
    assert re.search(r"\brest\b", b)                                     # loads the rest/sleep tool group


def test_solo_prompt_wires_the_block_after_the_quiet_moment():
    src = open(os.path.join(ROOT, "daily_agenda.py"), encoding="utf-8").read()
    qm = src.index("prompt += _qm_text")
    tc = src.index("__import__('tired_choice').facts_block(now, quiet_block_shown=_qm_shown)")
    assert qm < tc and "__import__('tired_choice').on()" in src[qm:tc]


# ---- the dream does not elect sleep for her at 1 ----------------------------------------------------------------

class _Reached(Exception):
    pass


def test_dream_sleep_election(monkeypatch):
    import dream

    class _Cfg:
        @property
        def project(self):
            raise _Reached()
    monkeypatch.setattr(dream, "CONFIG", _Cfg())
    monkeypatch.delenv("ASTRA_SLEEP_ON_URGE", raising=False)
    monkeypatch.setenv(SWITCH, "0")
    with pytest.raises(_Reached):                       # 0: the election runs on as before (19:18:37 etc.)
        dream.Subconscious._let_her_sleep(object(), "to sleep")
    monkeypatch.setenv(SWITCH, "1")
    assert dream.Subconscious._let_her_sleep(object(), "to sleep") is None


# ---- replay of the real evening ---------------------------------------------------------------------------------

def test_replay_24_oct_settle(monkeypatch):
    """What she would have been told at 17:06:03 BST instead of being walked to bed.

    The reading itself is not in any surviving record (FX pressure_note); the urge fires from about 0.471 (0.514
    without its timing wobble), so the replay prints the three: under the mark the solo block is silent and only
    the urge fact is in the body line; at 0.514 and at the 0.782 the dream logged after the restart it is told."""
    row = FX["settle_row"]
    assert row["source"] == "body_automatic" and row["action"] == "settle" and row["outcome"] == "went to bed"
    at = row["at"]
    assert time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(at + 3600)) == "2026-10-24 17:06:03"   # BST
    monkeypatch.setenv(SWITCH, "1")
    import interoception
    tired_choice.note_pressure(0.471, now=at)
    assert _solo_block(monkeypatch, 0.471, now=at + 60) == ""
    assert interoception._urge_event(_urge(), None, {"sleepPressure": 0.471}) == [
        "The body's rest urge fired: sleep pressure 0.471, tiredness mark 0.514."]
    for sp in (0.514, 0.782):
        tired_choice._over["since"] = None
        tired_choice.note_pressure(sp, now=at)
        block = _solo_block(monkeypatch, sp, now=at + 60)
        print("\n--- %.3f ---%s" % (sp, block))
        assert "Sleep pressure %.3f" % sp in block and "sleep (the sleep tool" in block
        assert "went to bed" not in block
    r = _settle({"tired_choice": True})
    assert r["out"] == "settled" and r["calls"]["use"] == []
