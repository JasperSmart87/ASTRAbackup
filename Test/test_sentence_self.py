"""ASTRA_SPECTRUM_SENTENCE_SELF (Wren, 18 Nov 2026): her own social replies read sentence by sentence.
Her answers: yes; weight 0.5; *action* marks ignored; a reply with no feeling sentence records nothing; opt-out by
[opt out] / "opt out" in a reply, back in with [opt in], marker left visible.
Runs against any tree on sys.path (ASTRA_ROOT, else the parent of this folder). ASTRA_SENTENCE_BASE (optional) = a
folder holding the ORIGINAL spectrum.py, for the "switch off = identical" checks. No live state is used."""
import importlib.util, json, os, sys, types

import pytest

ROOT = os.environ.get("ASTRA_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import spectrum as sp          # noqa: E402
import sentence_self as ss     # noqa: E402

SWITCHES = ("ASTRA_SPECTRUM_SENTENCE_SELF", "ASTRA_SPECTRUM_SENTENCE_SELF_WEIGHT", "ASTRA_SPECTRUM_SENTENCE_SELF_ACTIONS",
            "ASTRA_SPECTRUM_SENTENCE_SELF_NEUTRAL", "ASTRA_SPECTRUM_SENTENCE_SELF_POOL", "ASTRA_SPECTRUM_SENTENCE_SELF_AFFECT",
            "ASTRA_SPECTRUM_SENTENCE_SELF_OPTOUT", "ASTRA_PERSON_FEELINGS", "ASTRA_SPECTRUM_NEUTRAL_YIELD",
            "ASTRA_AFFECT_SIGNED_INTERACTION", "ASTRA_EMOTION_EXPRESS")
KNOWN = ["Jasper"]


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    for k in SWITCHES:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ASTRA_SPECTRUM", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_CLASSIFY", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_SKIP_TESTS", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_WATCH", "0")
    monkeypatch.setenv("ASTRA_SPECTRUM_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ASTRA_PERSON_FEELINGS_FILE", str(tmp_path / "pf.json"))
    sp.reset_runtime()
    yield monkeypatch
    sp.reset_runtime()


def on(mp, **kw):
    mp.setenv("ASTRA_SPECTRUM_SENTENCE_SELF", "1")
    for k, v in kw.items():
        mp.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_" + k, str(v))


class FakeClf:
    """One reading per sentence key. A reply of two or more sentences gets the diluted whole-reply reading (neutral)."""
    def __init__(self, table):
        self.table, self.seen = table, []
        self.thresholds = dict(sp.CARD_THRESHOLDS)

    def predict_raw(self, text):
        self.seen.append(text)
        base = {lab: 0.01 for lab in sp.GOEMOTIONS_LABELS}
        hit = [k for k in self.table if k in text]
        if len(sp.split_sentences(text)) <= 1 and len(hit) == 1:
            base.update(self.table[hit[0]])
            base.setdefault("neutral", 0.2)
        else:
            base["neutral"] = 0.75 if hit else 0.8
        return base

    def predict(self, text):
        return sp.apply_thresholds(self.predict_raw(text), self.thresholds)


class OnlyPredict:
    def predict(self, text):
        return [("neutral", 0.6)]


TABLE = {"Oh you are here": {"excitement": 0.44, "neutral": 0.21},
         "leaning into curiosity": {"curiosity": 0.82, "neutral": 0.17},
         "borderline": {"approval": 0.28, "neutral": 0.55}}
REPLY = "My body is quiet now. Oh you are here! I am steady."
STORE_T = 3000.0


def store(tmp_path, name="s"):
    return sp.SpectrumStore(directory=tmp_path / name, embedder=None, now_fn=lambda: STORE_T)


def turn(st, text, clf, sender="astra", speaker="Jasper", now=STORE_T, **meta):
    job = dict(meta)
    job.update({"text": text, "sender": sender, "speaker": speaker})
    return sp.process_turn(job, store=st, classifier=clf, known_names=KNOWN, now=now)


def read(text, clf=None, **_):
    clf = clf or FakeClf(TABLE)
    return ss.pooled(text, clf.predict_raw, sp.split_sentences, clf.thresholds)


# ------------------------------------------------------------------ the reading
def test_feeling_sentence_is_kept_at_half_weight_and_neutral_is_ignored():
    got = read(REPLY)
    assert [lab for lab, _ in got] == ["excitement"]
    assert got[0][1] == pytest.approx(0.22)
    assert "neutral" not in dict(got)


def test_weight_switch_clamped_and_defaults_to_half(env):
    assert ss.weight() == 0.5
    env.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_WEIGHT", "1.0"); assert read(REPLY)[0][1] == pytest.approx(0.44)
    env.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_WEIGHT", "9"); assert ss.weight() == 1.0
    env.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_WEIGHT", "0"); assert ss.weight() == 0.05
    env.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_WEIGHT", "zz"); assert ss.weight() == 0.5


def test_a_label_under_its_own_threshold_is_not_a_feeling():
    assert read("That is borderline. Fine.") == []


def test_strongest_reading_per_label_or_the_mean():
    clf = FakeClf({"one A": {"curiosity": 0.4}, "two B": {"curiosity": 0.6}})
    assert read("one A. two B.", clf)[0][1] == pytest.approx(0.30)
    os.environ["ASTRA_SPECTRUM_SENTENCE_SELF_POOL"] = "mean"
    try:
        assert read("one A. two B.", FakeClf({"one A": {"curiosity": 0.4}, "two B": {"curiosity": 0.6}}))[0][1] == pytest.approx(0.25)
    finally:
        del os.environ["ASTRA_SPECTRUM_SENTENCE_SELF_POOL"]


def test_two_feelings_in_one_reply_both_kept_in_order():
    got = read("Oh you are here! I am leaning into curiosity today.")
    assert [lab for lab, _ in got] == ["curiosity", "excitement"]


def test_action_marks_are_ignored_by_default_and_counted_on_request(env):
    clf = FakeClf(TABLE)
    read("*waves* Oh you are here!", clf)
    assert clf.seen and all("*" not in s for s in clf.seen)
    assert ss.clean("*waves* hi [opt out] there") == "hi there"
    env.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_ACTIONS", "count")
    clf2 = FakeClf(TABLE)
    read("*waves* Oh you are here!", clf2)
    assert any("*waves*" in s for s in clf2.seen)


def test_only_an_action_mark_means_nothing_to_read():
    clf = FakeClf(TABLE)
    assert read("*waves*", clf) == [] and clf.seen == []


def test_a_single_sentence_is_read_once():
    clf = FakeClf(TABLE)
    read("Oh you are here!", clf)
    assert len(clf.seen) == 1


# ------------------------------------------------------------------ the hook
def test_switch_off_returns_the_whole_reply_hits_untouched():
    clf = FakeClf(TABLE)
    hits = [("neutral", 0.7)]
    out, aff = sp._sentence_self_hits(clf, REPLY, STORE_T, hits)
    assert out is hits and aff is True and clf.seen == []


def test_no_feeling_sentence_records_nothing_unless_neutral_is_kept(env):
    on(env)
    clf = FakeClf(TABLE)
    out, aff = sp._sentence_self_hits(clf, "All quiet here. Nothing to add.", STORE_T, [("neutral", 0.7)])
    assert out == []
    env.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_NEUTRAL", "keep")
    out, _ = sp._sentence_self_hits(clf, "All quiet here. Nothing to add.", STORE_T, [("neutral", 0.7)])
    assert out == [("neutral", 0.7)]


def test_affect_can_be_left_alone(env):
    on(env)
    assert sp._sentence_self_hits(FakeClf(TABLE), REPLY, STORE_T, [])[1] is True
    env.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_AFFECT", "0")
    assert sp._sentence_self_hits(FakeClf(TABLE), REPLY, STORE_T, [])[1] is False


def test_a_classifier_without_predict_raw_falls_back(env):
    on(env)
    hits = [("neutral", 0.6)]
    out, aff = sp._sentence_self_hits(OnlyPredict(), REPLY, STORE_T, hits)
    assert out is hits and aff is True


def test_a_failure_falls_back_to_the_whole_reply(env):
    on(env)
    class Boom(FakeClf):
        def predict_raw(self, text):
            raise RuntimeError("model gone")
    hits = [("neutral", 0.6)]
    assert sp._sentence_self_hits(Boom(TABLE), REPLY, STORE_T, hits) == (hits, True)


# ------------------------------------------------------------------ through process_turn
def test_her_social_reply_feeds_the_moods_and_her_row(env, tmp_path):
    on(env)
    st = store(tmp_path)
    out = turn(st, REPLY, FakeClf(TABLE))
    assert "excitement" in st.state["moods_by_person"]["Jasper"]
    assert st.state["moods_by_person"]["Jasper"]["excitement"]["strength"] == pytest.approx(0.22)
    assert "neutral" not in st.state["moods_by_person"]["Jasper"]
    rows = [json.loads(l) for l in (tmp_path / "s" / "spectrum.jsonl").read_text().splitlines() if l.strip()]
    mine = [r for r in rows if r["kind"] == "emotion" and r["sender"] == "astra"]
    assert [x["label"] for x in mine[0]["labels"]] == ["excitement"]


def test_a_reply_with_no_feeling_writes_no_row(env, tmp_path):
    on(env)
    st = store(tmp_path)
    turn(st, "All quiet here. Nothing to add.", FakeClf(TABLE))
    assert not st.state.get("moods")
    p = tmp_path / "s" / "spectrum.jsonl"
    assert not p.exists() or not p.read_text().strip()


def test_her_pooled_labels_reach_the_person_record_as_mine(env, tmp_path):
    on(env)
    env.setenv("ASTRA_PERSON_FEELINGS", "1")
    book = {"Jasper": {"kind": "person"}}
    fake = types.ModuleType("people")
    fake._load = lambda: book
    fake.resolve = lambda n: n
    fake.aliases_of = lambda n: []
    env.setitem(sys.modules, "people", fake)
    import person_feelings
    st = store(tmp_path)
    turn(st, REPLY, FakeClf(TABLE))
    rec = person_feelings.recall("Jasper", now=STORE_T)
    assert [m["feeling"] for m in rec["mine"]] == ["excitement"]


def test_people_lines_and_private_turns_read_exactly_as_before(env, tmp_path):
    clf = FakeClf(TABLE)
    states = []
    for flag in (False, True):
        if flag:
            on(env)
        st = store(tmp_path, "u%d" % flag)
        turn(st, REPLY, clf, sender="user")
        turn(st, "Oh you are here! Oh you are here? A diary line.", clf, sender="astra", source="private", speaker="")
        s = json.loads(json.dumps(st.state)); s.pop("updated", None)
        states.append(json.dumps(s, sort_keys=True))
    assert states[0] == states[1]


def test_switch_off_a_reply_is_read_whole_as_before(env, tmp_path):
    st = store(tmp_path)
    turn(st, REPLY, FakeClf(TABLE))
    assert "neutral" in st.state["moods_by_person"]["Jasper"]
    assert "excitement" not in st.state["moods_by_person"]["Jasper"]


def test_the_affect_nudge_is_skipped_when_asked(env, tmp_path):
    import emotions_express as ee
    calls = []
    env.setattr(ee, "apply_hits", lambda hits, *a, **k: calls.append(list(hits)))
    on(env)
    turn(store(tmp_path, "a"), REPLY, FakeClf(TABLE))
    assert calls and calls[0][0][0] == "excitement"
    calls.clear()
    env.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_AFFECT", "0")
    turn(store(tmp_path, "b"), REPLY, FakeClf(TABLE))
    assert calls == []


# ------------------------------------------------------------------ her opt-out
def test_marker_reading_last_one_wins_and_prose_does_not_count():
    assert ss.last_marker("fine [opt out]") == "out"
    assert ss.last_marker('I will say "opt out" now') == "out"
    assert ss.last_marker("\u201copt out\u201d") == "out"
    assert ss.last_marker("[opt out] then [opt in]") == "in"
    assert ss.last_marker("[opt in] then [opt out]") == "out"
    assert ss.last_marker("I could opt out of that, or opt in.") is None
    assert ss.last_marker("[optout]") == "out"


def test_opt_out_in_her_reply_stops_the_pooling_until_opt_in(env, tmp_path):
    on(env)
    d = tmp_path / "data"
    st = store(tmp_path)
    clf = FakeClf(TABLE)
    turn(st, 'Quiet today. Oh you are here! I will say "opt out" for now.', clf)
    assert ss.opted_out(d) is True
    assert "excitement" not in st.state["moods_by_person"].get("Jasper", {})
    turn(st, REPLY, clf)                                   # still out: read whole, as today
    assert "neutral" in st.state["moods_by_person"]["Jasper"] and "excitement" not in st.state["moods_by_person"]["Jasper"]
    turn(st, "Back. Oh you are here! [opt in]", clf)
    assert ss.opted_out(d) is False
    assert "excitement" in st.state["moods_by_person"]["Jasper"]


def test_bracketed_opt_out_works_even_though_the_older_per_turn_skip_fires(env, tmp_path):
    on(env)
    st = store(tmp_path)
    assert turn(st, "Pausing this. [opt out]", FakeClf(TABLE)) is None      # older rule skips the turn itself
    assert ss.opted_out(tmp_path / "data") is True


def test_only_her_own_replies_can_opt_out_and_the_mechanism_has_its_own_switch(env, tmp_path):
    on(env)
    turn(store(tmp_path), 'please "opt out" now', FakeClf(TABLE), sender="user")
    assert ss.opted_out(tmp_path / "data") is False
    env.setenv("ASTRA_SPECTRUM_SENTENCE_SELF_OPTOUT", "0")
    turn(store(tmp_path, "z"), 'ok "opt out"', FakeClf(TABLE))
    assert ss.opted_out(tmp_path / "data") is False


def test_a_private_thought_with_the_marker_does_not_opt_out(env, tmp_path):
    on(env)
    turn(store(tmp_path), 'diary "opt out"', FakeClf(TABLE), source="private", speaker="")
    assert ss.opted_out(tmp_path / "data") is False


def test_switch_off_the_marker_changes_nothing_at_all(env, tmp_path):
    turn(store(tmp_path), 'ok "opt out" [opt out]', FakeClf(TABLE))
    assert not (tmp_path / "data" / ss.STATE_NAME).exists()


# ------------------------------------------------------------------ identity
def test_switch_off_identical_to_the_original_spectrum(env, tmp_path):
    base_dir = os.environ.get("ASTRA_SENTENCE_BASE")
    if not base_dir:
        pytest.skip("ASTRA_SENTENCE_BASE not set")
    spec = importlib.util.spec_from_file_location("spectrum_base", os.path.join(base_dir, "spectrum.py"))
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    seq = [("astra", REPLY, {}), ("user", "Oh you are here!", {}), ("astra", "All quiet here. Nothing to add.", {}),
           ("astra", 'diary "opt out"', {"source": "private", "speaker": ""}), ("astra", "ok [opt out] fine", {}),
           ("astra", "Oh you are here! I am leaning into curiosity today.", {})]
    outs = []
    for mod, name in ((base, "a"), (sp, "b")):
        clf = FakeClf(TABLE)
        st = mod.SpectrumStore(directory=tmp_path / name, embedder=None, now_fn=lambda: STORE_T)
        for i, (sender, text, meta) in enumerate(seq):
            job = {"text": text, "sender": sender, "speaker": "Jasper"}
            job.update(meta)
            mod.process_turn(job, store=st, classifier=clf, known_names=KNOWN, now=STORE_T + i)
        s = json.loads(json.dumps(st.state)); s.pop("updated", None)
        log = (tmp_path / name / "spectrum.jsonl")
        outs.append((json.dumps(s, sort_keys=True), log.read_text() if log.exists() else ""))
    assert outs[0] == outs[1]
    assert not (tmp_path / "data" / ss.STATE_NAME).exists()