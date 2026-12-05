"""ASTRA_SPECTRUM_NEUTRAL_YIELD (Wren, 18 Nov 2026): neutral must not hide a real feeling.

Astra's answer, 08:24 Europe/London: option B (neutral out of the top three unless nothing else exists), feelings hold and
fade like her other moods, neutral still shown in her own view as a plain line. With the switch off nothing changes."""
import tempfile
import pytest

import emotions_express as ee
import spectrum as sp

T = 2_000_000_000.0


class FakeAffect:
    def __init__(self):
        self.calls = []
        self._emotion = None

    def register_signed(self, label, v, a):
        self.calls.append((label, v, a))
        self._emotion = label


def make_store(moods, now=T):
    st = sp.SpectrumStore(directory=tempfile.mkdtemp(), now_fn=lambda: now, embedder=None, mood_half_life=1200.0)
    st.state["moods"] = {lab: {"strength": s, "last": T, "count": 3} for lab, s in moods.items()}
    return st


@pytest.fixture
def env(monkeypatch):
    for k in ("ASTRA_SPECTRUM_NEUTRAL_YIELD", "ASTRA_SPECTRUM_NEUTRAL_YIELD_MIN", "ASTRA_AFFECT_SIGNED_INTERACTION",
              "ASTRA_EMOTION_EXPRESS", "ASTRA_EMOTION_DECAY", "ASTRA_SPECTRUM_PROMPT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ASTRA_SPECTRUM", "1")
    monkeypatch.setenv("ASTRA_EMOTION_EXPRESS", "1")
    return monkeypatch


def use_store(env, store):
    env.setattr(sp, "get_store", lambda: store)
    return store


def test_curiosity_1_29_beats_neutral_1_52_when_on(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    st = use_store(env, make_store({"neutral": 1.52, "curiosity": 1.29}))
    assert ee.held_scores(st, T) == [("curiosity", pytest.approx(1.29))]
    assert ee.leading_non_neutral(st, T)[0] == "curiosity"
    out = ee.mood_extras({"valence": 0.1, "arousal": 0.0}, "neutral")
    assert out["emotion"] == "curiosity"
    assert out["idle"] == ee.idle_name("curiosity")
    assert out["express"] == ee.face_express("curiosity")
    assert out["top_emotions"] == [{"label": "curiosity", "percent": 100}]


def test_two_feelings_split_the_top_three_neutral_not_in_it(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    st = use_store(env, make_store({"neutral": 1.52, "curiosity": 1.29, "amusement": 0.93}))
    out = ee.mood_extras({}, "neutral")
    labels = [x["label"] for x in out["top_emotions"]]
    assert labels == ["curiosity", "amusement"] and "neutral" not in labels
    assert sum(x["percent"] for x in out["top_emotions"]) == 100


def test_all_neutral_still_reads_neutral_when_on(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    use_store(env, make_store({"neutral": 1.52}))
    assert ee.held_scores(None, T) == []
    out = ee.mood_extras({}, "neutral")
    assert out["emotion"] == "neutral" and out["top_emotions"] == [{"label": "neutral", "percent": 100}]


def test_feeling_fades_and_neutral_returns(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    st = use_store(env, make_store({"neutral": 1.52, "curiosity": 1.29}, now=T + 3 * 3600))
    assert ee.held_scores(st, T + 3 * 3600) == []
    assert ee.mood_extras({}, "neutral")["emotion"] == "neutral"
    st2 = make_store({"curiosity": 1.29})
    assert ee.held_scores(st2, T + 20 * 60)[0][0] == "curiosity"           # one half-life: 0.65, still held


def test_the_floor_is_adjustable(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD_MIN", "1.5")
    st = make_store({"curiosity": 1.29})
    assert ee.held_scores(st, T) == []


def test_switch_off_is_the_old_behaviour(env):
    st = use_store(env, make_store({"neutral": 1.52, "curiosity": 1.29}))
    assert ee.neutral_yield_on() is False
    out = ee.mood_extras({"valence": 0.1}, "neutral")
    assert out["emotion"] == "neutral" and out["top_emotions"] == [{"label": "neutral", "percent": 100}]
    assert out["express"] == ee.face_express("neutral")
    # empty label still falls back to the store's top non-neutral mood, exactly as before
    assert ee.mood_extras({}, None)["emotion"] == "curiosity"
    fact = sp.look_moods_fact(st, now=T)
    assert fact["fact"] == "Current moods (including my private thoughts): curiosity 100%."
    assert "neutral_percent" not in fact
    env.setenv("ASTRA_SPECTRUM_PROMPT", "1")
    assert sp.prompt_line(st, now=T) == "Current moods: curiosity 100%."


def test_a_neutral_only_line_does_not_overwrite_a_held_feeling(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    env.setenv("ASTRA_AFFECT_SIGNED_INTERACTION", "1")
    use_store(env, make_store({"neutral": 1.52, "curiosity": 1.29}))
    mgr = FakeAffect(); mgr._emotion = "amusement"
    env.setattr(ee, "_affect_manager", lambda: mgr)
    assert ee.apply_hits([("neutral", 0.69)]) == "curiosity"
    assert mgr.calls == [] and mgr._emotion == "curiosity"


def test_neutral_only_line_with_nothing_held_registers_neutral(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    env.setenv("ASTRA_AFFECT_SIGNED_INTERACTION", "1")
    use_store(env, make_store({"neutral": 1.52}))
    mgr = FakeAffect(); env.setattr(ee, "_affect_manager", lambda: mgr)
    assert ee.apply_hits([("neutral", 0.69)]) == "neutral"
    assert [c[0] for c in mgr.calls] == ["neutral"]


def test_switch_off_neutral_line_registers_neutral_even_with_a_held_feeling(env):
    env.setenv("ASTRA_AFFECT_SIGNED_INTERACTION", "1")
    use_store(env, make_store({"neutral": 1.52, "curiosity": 1.29}))
    mgr = FakeAffect(); env.setattr(ee, "_affect_manager", lambda: mgr)
    assert ee.apply_hits([("neutral", 0.69)]) == "neutral"
    assert [c[0] for c in mgr.calls] == ["neutral"]


def test_a_real_feeling_hit_is_unchanged_by_the_switch(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    env.setenv("ASTRA_AFFECT_SIGNED_INTERACTION", "1")
    use_store(env, make_store({"neutral": 1.52, "curiosity": 1.29}))
    mgr = FakeAffect(); env.setattr(ee, "_affect_manager", lambda: mgr)
    assert ee.apply_hits([("amusement", 0.93), ("neutral", 0.4)]) == "amusement"
    assert [c[0] for c in mgr.calls] == ["amusement"]


def test_her_own_view_keeps_neutral_as_a_plain_line(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    st = make_store({"neutral": 1.52, "curiosity": 1.29})
    fact = sp.look_moods_fact(st, now=T)
    assert fact["top_three"] == [{"label": "curiosity", "percent": 100}]
    assert fact["neutral_percent"] == round(100 * 1.52 / (1.52 + 1.29))
    assert "Neutral, as a plain baseline kept apart from these: 54%." in fact["fact"]
    env.setenv("ASTRA_SPECTRUM_PROMPT", "1")
    assert sp.prompt_line(st, now=T) == "Current moods: curiosity 100%. Neutral, as a plain baseline: 54%."


def test_her_own_view_with_only_neutral(env):
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "1")
    fact = sp.look_moods_fact(make_store({"neutral": 1.52}), now=T)
    assert fact["top_three"] == [] and fact["neutral_percent"] == 100
    assert "nothing but neutral" in fact["fact"]
    env.setenv("ASTRA_SPECTRUM_NEUTRAL_YIELD", "0")
    assert sp.look_moods_fact(make_store({"neutral": 1.52}), now=T)["fact"].startswith("No current mood examples")


def test_launcher_line_present_once_and_crlf_intact():
    import pathlib
    raw = (pathlib.Path(__file__).resolve().parent.parent / "run_astra.bat").read_bytes()
    assert raw.count(b'set "ASTRA_SPECTRUM_NEUTRAL_YIELD=1"\r\n') in (0, 1)
    assert raw.count(b"\n") == raw.count(b"\r\n")
