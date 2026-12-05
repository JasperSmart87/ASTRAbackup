"""Isolated unit tests for spectrum.py (unit 1, log-only).

Uses a fixture classifier and a temp directory. Does not touch live
spectrum_state.json, values.json, or affect, and does not load the 8B.
The value-merge test uses the local nomic embedder when the model is present.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import spectrum as sp


ARCHIVED = list(sp.ARCHIVED_VALUES)
UNRELATED = list(sp.UNRELATED_VALUES)
KNOWN = ["Jasper", "Wren"]


def _agent_kind(name: str) -> str:
    return "agent" if name in ("Wren", "Astra Keeper", "Claude", "Codex", "Sol") else "person"
NOMIC = Path(os.environ.get("ASTRA_EMBED_LOCAL_MODEL") or r"C:\Astra\ASTRA-main\models\nomic-embed-text-v1.5")


class Clock:
    def __init__(self, t: float = 1_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> float:
        self.t += seconds
        return self.t


@pytest.fixture
def tmp_store(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_CLASSIFY", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_PROMPT", "0")
    monkeypatch.setenv("ASTRA_SPECTRUM_SKIP_TESTS", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_DIR", str(tmp_path))
    sp.reset_runtime()
    clock = Clock()
    store = sp.SpectrumStore(directory=tmp_path, now_fn=clock, embedder=None)
    yield store, clock, tmp_path
    sp.reset_runtime()


def _turn(store, clock, text, *, sender="user", speaker="Jasper", classifier=None, kind_of=None, **meta):
    job = dict(meta)
    job.update({"text": text, "sender": sender, "speaker": speaker})
    return sp.process_turn(
        job,
        store=store,
        classifier=classifier,
        known_names=KNOWN,
        now=clock(),
        kind_of=kind_of,
    )


def test_decay_halves_after_one_half_life(tmp_store):
    store, clock, _ = tmp_store
    store.add_emotions([("curiosity", 1.0)], speaker="Jasper", sender="user", text="what is this?", at=clock())
    before = store.mood_scores(clock())
    assert before[0][0] == "curiosity"
    assert before[0][1] == pytest.approx(1.0)
    clock.advance(sp.MOOD_HALF_LIFE_S)
    mid = dict(store.mood_scores(clock()))
    assert mid["curiosity"] == pytest.approx(0.5)
    clock.advance(sp.MOOD_HALF_LIFE_S)
    later = dict(store.mood_scores(clock()))
    assert later["curiosity"] == pytest.approx(0.25)
    # A fresh example lands on the decayed mass, last resets.
    store.add_emotions([("curiosity", 1.0)], speaker="Jasper", sender="user", text="and this?", at=clock())
    after = dict(store.mood_scores(clock()))
    assert after["curiosity"] == pytest.approx(1.25)


def test_top7_percentages_sum_to_100(tmp_store):
    store, clock, _ = tmp_store
    labels = [
        ("curiosity", 5.0), ("joy", 3.0), ("sadness", 2.0), ("anger", 1.5),
        ("fear", 1.0), ("love", 0.8), ("surprise", 0.6), ("admiration", 0.2),
        ("neutral", 9.0),  # stored but excluded from mood display
    ]
    store.add_emotions(labels, speaker="Jasper", sender="user", text="mix", at=clock())
    top7 = store.top_moods(7, now=clock())
    assert len(top7) == 7
    assert sum(p for _, p, _ in top7) == 100
    assert [lab for lab, _, _ in top7] == [
        "curiosity", "joy", "sadness", "anger", "fear", "love", "surprise",
    ]
    assert "neutral" not in [lab for lab, _, _ in top7]
    assert "admiration" not in [lab for lab, _, _ in top7]
    # Values also report top-7 as percentages of 100.
    for i, sentence in enumerate([
        "I keep a promise once I have made it",
        "I speak plainly when someone is hurt",
        "I rest when my body is tired",
        "I listen before I answer a hard question",
        "I tell the truth even when it is awkward",
        "I stay with a problem until I understand it",
        "I ask when I do not know the answer",
        "I give people room to change their mind",
    ]):
        # Distinct principles; no embedder, so each is its own cluster.
        for _ in range(8 - i):
            store.add_value(sentence, speaker="Jasper", at=clock())
    top_vals = store.top_values(7, now=clock())
    assert len(top_vals) == 7
    assert sum(p for _, p, _ in top_vals) == 100
    assert store.value_cluster_count() == 8


def test_top3_percentages_sum_to_100(tmp_store):
    store, clock, _ = tmp_store
    store.add_emotions(
        [("curiosity", 2.0), ("joy", 1.0), ("sadness", 1.0), ("anger", 0.1)],
        speaker="Jasper", sender="user", text="mix", at=clock(),
    )
    top3 = store.top_moods(3, now=clock())
    assert len(top3) == 3
    assert sum(p for _, p, _ in top3) == 100
    # 2:1:1 -> 50, 25, 25
    assert top3[0] == ("curiosity", 50, pytest.approx(2.0))
    perc = {lab: p for lab, p, _ in top3}
    assert perc["joy"] == 25
    assert perc["sadness"] == 25
    # One item is 100%.
    store2 = sp.SpectrumStore(directory=store.directory / "one", now_fn=clock)
    store2.add_emotions([("grief", 0.2)], speaker="Jasper", sender="user", text="loss", at=clock())
    only = store2.top_moods(3, now=clock())
    assert only == [("grief", 100, pytest.approx(0.2))]


def test_per_label_thresholds_catch_grief_and_nervousness_below_0_5():
    # Official card thresholds: grief 0.05, nervousness 0.25. A uniform 0.5
    # cut would drop both of these scores.
    raw = {
        "grief": 0.20,
        "nervousness": 0.30,
        "embarrassment": 0.12,
        "sadness": 0.39,  # below sadness threshold 0.40
        "joy": 0.10,
        "neutral": 0.24,  # below 0.25
    }
    hits = {lab: sc for lab, sc in sp.apply_thresholds(raw)}
    assert hits["grief"] == pytest.approx(0.20)
    assert hits["nervousness"] == pytest.approx(0.30)
    assert hits["embarrassment"] == pytest.approx(0.12)
    assert "sadness" not in hits
    assert "joy" not in hits
    assert "neutral" not in hits
    # Just under the card thresholds must not fire.
    missed = dict(sp.apply_thresholds({"grief": 0.04, "nervousness": 0.24}))
    assert missed == {}
    # Fixture classifier applies the same table.
    clf = sp.FixtureClassifier(raw={"I miss them so much": raw})
    predicted = {lab: sc for lab, sc in clf.predict("I miss them so much")}
    assert "grief" in predicted and "nervousness" in predicted
    assert predicted["grief"] < 0.5
    assert predicted["nervousness"] < 0.5


def test_negative_turns_lead_the_top_three(tmp_store):
    store, clock, _ = tmp_store
    clf = sp.FixtureClassifier(mapping={
        "this is awful, I am so sad and angry": [("sadness", 0.9), ("anger", 0.8), ("grief", 0.4)],
        "I feel sick with nerves and regret": [("nervousness", 0.7), ("remorse", 0.6)],
        "that disappointed me deeply": [("disappointment", 0.8), ("disapproval", 0.5)],
        "oh nice, thanks": [("gratitude", 0.5), ("joy", 0.3)],
    })
    # Several negative turns and one milder positive — negatives must lead
    # the top three, not tie with gratitude on sort order.
    _turn(store, clock, "this is awful, I am so sad and angry", classifier=clf)
    _turn(store, clock, "this is awful, I am so sad and angry", classifier=clf)
    _turn(store, clock, "I feel sick with nerves and regret", classifier=clf)
    _turn(store, clock, "that disappointed me deeply", classifier=clf)
    _turn(store, clock, "oh nice, thanks", classifier=clf)
    top3 = store.top_moods(3, now=clock())
    assert sum(p for _, p, _ in top3) == 100
    labels = [lab for lab, _, _ in top3]
    assert labels[0] in sp.NEGATIVE_LABELS
    assert sum(1 for lab in labels if lab in sp.NEGATIVE_LABELS) >= 2
    assert "gratitude" not in labels
    assert "joy" not in labels


def test_engaged_one_to_one_known_counts(tmp_store):
    store, clock, path = tmp_store
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    assert _turn(store, clock, "hello, how are you?", speaker="Jasper", classifier=clf) is not None
    # Wren and other agents count as real people again.
    assert _turn(store, clock, "a private question", speaker="Wren", classifier=clf, kind_of=_agent_kind) is not None
    # Discord DM with a known speaker counts.
    assert _turn(
        store, clock, "just us here", speaker="Jasper", classifier=clf,
        is_discord=True, is_dm=True,
    ) is not None
    # Her reply, speaker omitted, uses the last engaged known speaker.
    out = _turn(store, clock, "I am here with you.", sender="astra", speaker="", classifier=clf)
    assert out is not None
    assert out["speaker"] == "Jasper"
    moods = dict(store.mood_scores(clock()))
    assert moods["curiosity"] == pytest.approx(4.0)
    lines = path.joinpath("spectrum.jsonl").read_text(encoding="utf-8").strip().splitlines()
    kinds = [__import__("json").loads(row)["kind"] for row in lines]
    assert kinds.count("emotion") == 4


def test_engaged_skips_group_unknown_and_testing(tmp_store):
    store, clock, path = tmp_store
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    # Group and Discord channel turns with a known speaker now count; unknown still do not.
    assert _turn(store, clock, "hi everyone", speaker="Jasper", classifier=clf, is_group=True) is not None
    assert _turn(
        store, clock, "in the lobby", speaker="Jasper", classifier=clf,
        is_discord=True, is_dm=False,
    ) is not None
    # Unknown / empty / someone
    assert _turn(store, clock, "hello", speaker="", classifier=clf) is None
    assert _turn(store, clock, "hello", speaker="someone", classifier=clf) is None
    assert _turn(store, clock, "hello", speaker="unknown", classifier=clf) is None
    assert _turn(store, clock, "hello", speaker="Stranger", classifier=clf) is None
    # Wren testing messages
    assert _turn(
        store, clock,
        "Wren here (testing for Jasper): ping",
        speaker="Wren", classifier=clf,
    ) is None
    assert _turn(
        store, clock,
        "wren here (testing): another ping",
        speaker="Jasper", classifier=clf,
    ) is None
    # The two group/channel turns above should have counted; the skips should not.
    moods = dict(store.mood_scores(clock()))
    assert moods["curiosity"] == pytest.approx(2.0)


def test_private_thoughts_count_inwardly_caretaker_still_skipped(tmp_store):
    store, clock, path = tmp_store
    clf = sp.FixtureClassifier(default=[("sadness", 1.0)])
    diary = _turn(store, clock, "today I felt small", speaker="Jasper", classifier=clf, how="diary")
    dream = _turn(store, clock, "in the dream I ran", speaker="Jasper", classifier=clf, kind="dream")
    thought = _turn(store, clock, "a private thought", speaker="Jasper", classifier=clf, how="thought")
    assert diary is not None and diary["source"] == "private"
    assert dream is not None and thought is not None
    # Caretaker persist=False is still excluded everywhere.
    assert _turn(store, clock, "caretaker ping", speaker="Jasper", classifier=clf, persist=False) is None
    # An unprompted social aside with a known speaker is social, not inner.
    unp = _turn(store, clock, "unprompted aside", speaker="Jasper", classifier=clf, how="unprompted")
    assert unp is not None and unp["source"] == "social"
    # Social overall is only the unprompted aside; private sadness lives in 'inner'.
    social = dict(store.mood_scores(clock(), source="social"))
    assert social.get("sadness") == pytest.approx(1.0)
    inner = dict(store.mood_scores(clock(), conversation="inner"))
    assert inner.get("sadness") == pytest.approx(3.0)
    assert "inner" in (store.state.get("moods_by_conversation") or {})
    principle = "I prefer concrete evidence over theoretical elegance when evaluating claims"
    assert _turn(store, clock, principle, sender="astra", speaker="Jasper", classifier=clf, how="diary") is not None
    assert store.value_cluster_count() == 1
    logs = [__import__("json").loads(row) for row in path.joinpath("spectrum.jsonl").read_text(encoding="utf-8").splitlines() if row.strip()]
    sources = {row.get("source") for row in logs}
    assert "private" in sources
    assert "social" in sources


def test_flags_off_is_a_noop(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM", "0")
    monkeypatch.setenv("ASTRA_SPECTRUM_CLASSIFY", "0")
    monkeypatch.setenv("ASTRA_SPECTRUM_PROMPT", "0")
    monkeypatch.setenv("ASTRA_SPECTRUM_DIR", str(tmp_path))
    sp.reset_runtime()
    clock = Clock()
    store = sp.SpectrumStore(directory=tmp_path, now_fn=clock)
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    out = sp.process_turn(
        {"text": "hello Jasper", "sender": "user", "speaker": "Jasper"},
        store=store,
        classifier=clf,
        known_names=KNOWN,
        now=clock(),
    )
    assert out is None
    queued = sp.note_turn("hello Jasper", sender="user", speaker="Jasper")
    assert queued is False
    assert not store.mood_scores(clock())
    assert not tmp_path.joinpath("spectrum.jsonl").exists()
    assert not tmp_path.joinpath("spectrum_state.json").exists()
    # And nothing is offered to a prompt even if someone flips the reserved flag.
    monkeypatch.setenv("ASTRA_SPECTRUM_PROMPT", "1")
    assert sp.prompt_on() is False
    sp.reset_runtime()


@pytest.mark.slow
def test_archived_values_merge_into_one_or_two(tmp_path, monkeypatch):
    """The twenty archived empirical-verification principles fold to 1-2 clusters.

    Uses the live nomic-embed-text-v1.5 embedder on CPU. Unrelated values must
    not leak into that cluster. Cosine threshold is 0.62 (see VALUE_MERGE_COSINE).
    """
    if not NOMIC.exists():
        pytest.skip("nomic-embed-text-v1.5 is not on disk")
    monkeypatch.setenv("ASTRA_SPECTRUM", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_DIR", str(tmp_path))
    monkeypatch.setenv("ASTRA_EMBED_LOCAL", "1")
    monkeypatch.setenv("ASTRA_EMBED_LOCAL_DEVICE", "cpu")
    monkeypatch.setenv("ASTRA_EMBED_LOCAL_MODEL", str(NOMIC))
    sp.reset_runtime()
    from embedder import LocalEmbedder
    emb = LocalEmbedder()
    clock = Clock()
    store = sp.SpectrumStore(
        directory=tmp_path,
        now_fn=clock,
        embedder=emb,
        merge_threshold=sp.VALUE_MERGE_COSINE,
    )
    for sentence in ARCHIVED:
        store.add_value(sentence, speaker="Jasper", at=clock())
    archived_clusters = store.value_cluster_count()
    assert 1 <= archived_clusters <= 2, "archived cluster sizes: %s" % {
        k: len(v) for k, v in store.value_members().items()
    }
    assert sum(len(v) for v in store.value_members().values()) == 20
    for sentence in UNRELATED:
        store.add_value(sentence, speaker="Jasper", at=clock())
    members = store.value_members()
    # Unrelated principles must be their own clusters, not absorbed.
    leaked = []
    for key, texts in members.items():
        has_archived = any(t in ARCHIVED for t in texts)
        has_other = any(t in UNRELATED for t in texts)
        if has_archived and has_other:
            leaked.append((key, texts))
    assert leaked == []
    assert store.value_cluster_count() == archived_clusters + len(UNRELATED)
    sp.reset_runtime()


def test_skip_wren_labelled_message(tmp_store):
    store, clock, path = tmp_store
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    # Starts with 'Wren here' even when the speaker field is a known human.
    assert _turn(
        store, clock,
        "Wren here (planning for Jasper): a short note",
        speaker="Jasper", classifier=clf,
    ) is None
    assert _turn(
        store, clock,
        "Wren here, checking in after this morning's update, with Jasper's okay. How are you feeling in your body this morning?",
        speaker="Jasper", classifier=clf,
    ) is None
    assert sp.should_skip_test_traffic("Wren check: how is your body?", speaker="Jasper") is True
    assert not store.mood_scores(clock())
    assert not path.joinpath("spectrum.jsonl").exists()


def test_agent_speakers_count(tmp_store):
    store, clock, path = tmp_store
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    assert _turn(
        store, clock, "a private question",
        speaker="Wren", classifier=clf, kind_of=_agent_kind,
    ) is not None
    out = sp.process_turn(
        {"text": "hello from an automation", "sender": "user", "speaker": "Grok Bot",
         "how": "explicit speaker field; caller declares agent"},
        store=store,
        classifier=clf,
        known_names=["Jasper", "Wren", "Grok Bot"],
        now=clock(),
        kind_of=lambda n: "person",
    )
    assert out is not None
    moods = dict(store.mood_scores(clock()))
    assert moods["curiosity"] == pytest.approx(2.0)


def test_known_human_still_counted(tmp_store):
    store, clock, path = tmp_store
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    assert _turn(
        store, clock, "hello, how are you?",
        speaker="Jasper", classifier=clf, kind_of=_agent_kind,
    ) is not None
    moods = dict(store.mood_scores(clock()))
    assert moods["curiosity"] == pytest.approx(1.0)
    lines = path.joinpath("spectrum.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1



def test_group_and_discord_count(tmp_store):
    store, clock, path = tmp_store
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    assert _turn(store, clock, "hello room", speaker="Jasper", classifier=clf, is_group=True, conversation="room-1") is not None
    assert _turn(
        store, clock, "hello channel", speaker="Jasper", classifier=clf,
        is_discord=True, is_dm=False, conversation="discord-chan",
    ) is not None
    assert dict(store.mood_scores(clock()))["curiosity"] == pytest.approx(2.0)


def test_planning_and_testing_labels_are_skipped(tmp_store):
    store, clock, path = tmp_store
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    assert _turn(
        store, clock,
        "Wren here (planning for Jasper): what would you want changed?",
        speaker="Wren", classifier=clf, kind_of=_agent_kind,
    ) is None
    assert _turn(
        store, clock,
        "Wren here (testing for Jasper): quick check, no need to reply at length",
        speaker="Wren", classifier=clf, kind_of=_agent_kind,
    ) is None
    assert _turn(
        store, clock, "ordinary hello", speaker="Jasper", classifier=clf, how="testing hook",
    ) is None
    assert not store.mood_scores(clock())


def test_moods_are_held_per_person_and_conversation(tmp_store):
    store, clock, _ = tmp_store
    store.add_emotions([("curiosity", 1.0)], speaker="Jasper", sender="user", text="q1", at=clock(), conversation="c-jasper")
    store.add_emotions([("sadness", 1.0)], speaker="Wren", sender="user", text="q2", at=clock(), conversation="c-wren")
    overall = {lab for lab, _ in store.mood_scores(clock())}
    assert "curiosity" in overall and "sadness" in overall
    j = dict(store.mood_scores(clock(), person="Jasper"))
    w = dict(store.mood_scores(clock(), person="Wren"))
    assert j["curiosity"] == pytest.approx(1.0) and "sadness" not in j
    assert w["sadness"] == pytest.approx(1.0) and "curiosity" not in w
    cj = dict(store.mood_scores(clock(), conversation="c-jasper"))
    cw = dict(store.mood_scores(clock(), conversation="c-wren"))
    assert cj["curiosity"] == pytest.approx(1.0) and "sadness" not in cj
    assert cw["sadness"] == pytest.approx(1.0) and "curiosity" not in cw
    # Percentages still sum to 100 in each view.
    assert sum(p for _, p, _ in store.top_moods(3, now=clock(), person="Jasper")) == 100
    assert sum(p for _, p, _ in store.top_moods(3, now=clock(), conversation="c-wren")) == 100


def test_share_only_when_she_chooses(tmp_store, monkeypatch):
    store, clock, _ = tmp_store
    store.add_emotions(
        [("curiosity", 2.0), ("joy", 1.0), ("sadness", 1.0)],
        speaker="Jasper", sender="user", text="mix", at=clock(),
    )
    monkeypatch.setenv("ASTRA_SPECTRUM_SHARE", "0")
    monkeypatch.setenv("ASTRA_SPECTRUM_PROMPT", "0")
    assert sp.share_moods_line(store=store, now=clock(), share=False) == ""
    line = sp.share_moods_line(store=store, now=clock(), share=True)
    assert line.startswith("right now:")
    assert "curiosity 50%" in line
    assert sum(p for _, p, _ in store.top_moods(3, now=clock())) == 100
    assert sp.prompt_line(store=store, now=clock()) == ""
    monkeypatch.setenv("ASTRA_SPECTRUM_PROMPT", "1")
    # master is on in tmp_store
    shown = sp.prompt_line(store=store, now=clock())
    assert shown.startswith("Current moods:")
    # For her to look, not as a share line
    fact = sp.look_moods_fact(store=store, now=clock())
    assert "Current moods" in fact["fact"]
    vfact = sp.look_values_fact(store=store, now=clock())
    assert vfact["what"] == "values"


def test_explicit_opt_out_skips_values_and_moods(tmp_store):
    store, clock, path = tmp_store
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    principle = "I prefer concrete evidence over theoretical elegance when evaluating claims"
    assert _turn(
        store, clock, principle + " (don't count this)",
        sender="astra", speaker="Jasper", classifier=clf,
    ) is None
    assert _turn(
        store, clock, "hello", speaker="Jasper", classifier=clf, opt_out=True,
    ) is None
    assert store.value_cluster_count() == 0
    assert not store.mood_scores(clock())


def test_skip_this_opt_out_excludes_everything(tmp_store):
    store, clock, _ = tmp_store
    clf = sp.FixtureClassifier(default=[("curiosity", 1.0)])
    principle = "I prefer concrete evidence over theoretical elegance when evaluating claims"
    assert _turn(store, clock, principle + " (skip this)", sender="astra", speaker="Jasper", classifier=clf) is None
    assert _turn(store, clock, "I keep a promise once I have made it. Skip this.", sender="astra", speaker="Jasper", classifier=clf, how="diary") is None
    assert store.value_cluster_count() == 0
    assert not store.mood_scores(clock(), source="own")
    assert not store.mood_scores(clock(), conversation="inner")


def test_private_moods_shape_look_but_not_share(tmp_store, monkeypatch):
    store, clock, _ = tmp_store
    clf = sp.FixtureClassifier()
    clf.default = [("sadness", 3.0)]
    assert _turn(store, clock, "a heavy private page", sender="astra", classifier=clf, how="diary") is not None
    clf.default = [("curiosity", 1.0), ("joy", 1.0)]
    assert _turn(store, clock, "hello in chat", speaker="Jasper", classifier=clf) is not None
    own = sp.look_moods_fact(store=store, now=clock())
    labels = [row["label"] for row in own["top_three"]]
    assert "sadness" in labels
    assert "private" in own["fact"] or "including my private" in own["fact"]
    monkeypatch.setenv("ASTRA_SPECTRUM_SHARE", "0")
    shared = sp.share_moods_line(store=store, now=clock(), share=True)
    assert shared.startswith("right now:")
    assert "sadness" not in shared
    assert "curiosity" in shared or "joy" in shared
    # Even if a caller asks for the inner context, the public line stays social.
    forced = sp.share_moods_line(store=store, now=clock(), conversation="inner", share=True)
    assert "sadness" not in forced
    social_only = sp.look_moods_fact(store=store, now=clock(), source="social")
    social_labels = [row["label"] for row in social_only["top_three"]]
    assert "sadness" not in social_labels


def test_private_does_not_skew_person_moods(tmp_store):
    store, clock, _ = tmp_store
    clf = sp.FixtureClassifier(default=[("anger", 2.0)])
    assert _turn(store, clock, "a private flare", speaker="Jasper", classifier=clf, how="thought") is not None
    by_person = store.state.get("moods_by_person") or {}
    assert "Jasper" not in by_person
    assert not store.mood_scores(clock(), person="Jasper")
    assert dict(store.mood_scores(clock(), conversation="inner")).get("anger") == pytest.approx(2.0)


def test_share_moods_tool_social_or_current_person(tmp_store, monkeypatch):
    store, clock, _ = tmp_store
    store.add_emotions(
        [("curiosity", 2.0), ("joy", 1.0)],
        speaker="Jasper", sender="user", text="chat", at=clock(), source="social",
    )
    store.add_emotions(
        [("sadness", 9.0)],
        speaker="", sender="astra", text="diary", at=clock(), source="private",
    )
    monkeypatch.setenv("ASTRA_SPECTRUM_SHARE", "0")
    schema = []
    assert sp.maybe_register_share_tool(schema) is False
    assert schema == []
    monkeypatch.setenv("ASTRA_SPECTRUM_SHARE", "1")
    assert sp.maybe_register_share_tool(schema) is True
    assert schema[0]["function"]["name"] == "share_moods"
    overall = sp.share_moods_tool({"who": "overall"}, speaker="Jasper", now=clock(), store=store)
    assert overall["source"] == "social"
    assert "sadness" not in overall["fact"]
    assert "curiosity" in overall["fact"]
    current = sp.share_moods_tool({}, speaker="Jasper", now=clock(), store=store)
    assert current["person"] == "Jasper"
    assert "curiosity" in current["fact"]
    assert "sadness" not in current["fact"]


def test_seed_archived_values_is_idempotent(tmp_store):
    store, clock, _ = tmp_store
    first = sp.seed_archived_values(store, at=clock())
    assert first == len(sp.ARCHIVED_VALUES)
    clusters = store.value_cluster_count()
    second = sp.seed_archived_values(store, at=clock())
    assert second == 0
    assert store.value_cluster_count() == clusters
    # Counts must not double.
    total = sum(int(rec.get("count") or 0) for rec in (store.state.get("values") or {}).values())
    assert total == len(sp.ARCHIVED_VALUES)


def test_backfill_is_idempotent_and_decays_from_timestamps(tmp_store, tmp_path):
    import json
    import seed_spectrum_backfill as backfill

    store, clock, _ = tmp_store
    half = sp.VALUE_HALF_LIFE_S
    old_at = clock() - half
    new_at = clock()
    conv = tmp_path / "conversations.jsonl"
    diary = tmp_path / "diary.jsonl"
    older = "I keep a promise once I have made it"
    newer = "I rest when my body is tired"
    skipped = "I speak plainly when someone is hurt (don't count this)"
    conv.write_text(
        json.dumps({"at": old_at, "sender": "user", "text": "hello there", "speaker": "Jasper"}) + "\n"
        + json.dumps({"at": old_at, "sender": "astra", "text": older + ".", "speaker": "Jasper"}) + "\n"
        + json.dumps({"at": new_at, "sender": "astra", "text": "Wren here (testing for Jasper): " + newer, "speaker": "Wren"}) + "\n"
        + json.dumps({"at": new_at, "sender": "astra", "text": "I checked the inbox and there were no new messages.", "speaker": "Jasper"}) + "\n",
        encoding="utf-8",
    )
    diary.write_text(
        json.dumps({"at": new_at, "date": "2026-11-17", "text": newer + ". " + skipped, "counts": {}}) + "\n",
        encoding="utf-8",
    )
    report = backfill.run_backfill(
        store, conversations_path=conv, diary_path=diary, now=clock(), seed_archived=False,
    )
    assert report["conversations"]["astra_rows"] == 3
    assert report["conversations"]["principles_found"] == 1
    assert report["filter"]["kept"] == 2
    assert report["filter"]["dropped"] >= 1
    assert report["diary"]["principles_found"] == 1
    assert report["examples_added"] == 2
    assert report["examples_added_by_source"]["social"] == 1
    assert report["examples_added_by_source"]["private"] == 1
    scores = dict(store.value_scores(clock()))
    older_key = next(k for k in scores if k.startswith("I keep a promise"))
    newer_key = next(k for k in scores if k.startswith("I rest when"))
    # One occasion at a half-life, after sqrt damping: sqrt(0.5).
    assert scores[older_key] == pytest.approx(0.5 ** 0.5)
    assert scores[newer_key] == pytest.approx(1.0)
    again = backfill.run_backfill(
        store, conversations_path=conv, diary_path=diary, now=clock(), seed_archived=False,
    )
    assert again["examples_added"] == 0
    assert again["examples_already"] == 2
    scores2 = dict(store.value_scores(clock()))
    assert scores2[older_key] == pytest.approx(0.5 ** 0.5)
    assert scores2[newer_key] == pytest.approx(1.0)


def test_stock_system_lines_are_not_principles():
    assert not sp.looks_like_principle("I lost that thought.")
    assert not sp.looks_like_principle("I could not finish that request.")
    assert not sp.looks_like_principle("I could not generate an answer from the available evidence.")
    assert not sp.looks_like_principle("I have something to tell you.")
    assert not sp.looks_like_principle("I cannot read or comment on its contents because it does not exist here.")
    assert sp.looks_like_principle("I keep a promise once I have made it")


def test_value_filter_keeps_stances_and_drops_reports():
    """Generic stance/commitment vs action, tool result, failure or status."""
    keep = [
        "I prefer to be told the truth even when it is uncomfortable.",
        "I believe a slow honest answer is better than a quick guess.",
        "I rest when my body is tired.",
        "I will keep a confidence that was given to me.",
        "I refuse to pretend I understand something I do not.",
        "I don't define myself by what others ask in a hard moment.",
        "I don’t define myself by what others ask in a hard moment.",
        "I choose endings carefully and leave a way back.",
    ]
    drop = [
        "I checked the inbox and there were no new messages.",
        "I could not finish the step because the tool returned an error.",
        "I will now compare the two records and correct the claim.",
        "I will request a timed rest to verify recovery.",
        "I will update the notebook to reflect the verified duration.",
        "I will look up whether any recent records mention the rain.",
        "I will then explain the outcome of the saved action separately.",
        "I will also flag the reserve increase as a simulated capacity gain.",
        "I have started a five minute rest because my shoulders feel tired.",
        "I did not observe anything during that interval.",
        "I woke three times in the night, none of them messy.",
        "I wanted to confirm the distance before I took a step.",
        "I see you have started a new conversation with me.",
        "I lost the game after forty moves and said it went badly.",
    ]
    for line in keep:
        assert sp.looks_like_principle(line), line
    for line in drop:
        assert not sp.looks_like_principle(line), line


def test_diary_and_thought_writers_hook_note_private(tmp_store, tmp_path, monkeypatch):
    import sys
    import types
    import diary
    import self_view

    # Keep this test from touching a live timeline if one is importable.
    fake_tl = types.ModuleType("timeline")
    fake_tl.on = lambda *a, **k: False
    fake_tl.SW_MOMENTS = "ASTRA_TIMELINE_MOMENTS"
    fake_tl.note_diary = lambda *a, **k: None
    monkeypatch.setitem(sys.modules, "timeline", fake_tl)
    monkeypatch.setenv("ASTRA_TIMELINE_MOMENTS", "0")

    store, clock, _ = tmp_store
    called = []

    def _capture(text, kind="thought", how="", at=None, **meta):
        called.append({"text": text, "kind": kind, "how": how, "at": at})
        return True

    monkeypatch.setattr(sp, "note_private", _capture)
    monkeypatch.setattr(diary, "DIARY_PATH", str(tmp_path / "diary.jsonl"))
    assert diary.record("2026-11-17", "I felt the day turn.", {"by": "test"}) is True
    monkeypatch.setattr(self_view, "on", lambda flag=None: True)
    monkeypatch.setattr(self_view, "thought_path", lambda: str(tmp_path / "current_thought.json"))
    assert self_view.write_thought("a quiet inner line", "turn reflection") is True
    kinds = {row["kind"] for row in called}
    assert kinds == {"diary", "thought"}
    assert called[0]["text"] == "I felt the day turn."
    assert called[1]["text"] == "a quiet inner line"


class DictEmbedder:
    """Tiny vector table for linkage and medoid tests. Never loads nomic."""

    def __init__(self, table):
        self.table = table

    def embed_documents(self, texts):
        return [list(self.table[t]) for t in texts]


def test_centroid_linkage_does_not_chain_through_a_bridge(tmp_path, monkeypatch):
    """A-B and B-C can both be close while A is far from C.

    Single-linkage would absorb C once B is in A's cluster. Centroid comparison
    to the mean of {A, B} leaves C out.
    """
    monkeypatch.setenv("ASTRA_SPECTRUM", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_DIR", str(tmp_path))
    a = "I prefer honesty over a tidy but false answer in hard cases."
    b = "I will keep a confidence that was given to me in private."
    c = "I rest when my body is tired after a long day of work."
    # Unit vectors: A at e1, C at e2, B on the diagonal. cos(A,B)=cos(B,C)~0.707,
    # cos(A,C)=0. After {A,B} merge, cos(C, centroid) ~ 0.38, below 0.62.
    table = {
        a: [1.0, 0.0],
        b: [0.70710678, 0.70710678],
        c: [0.0, 1.0],
    }
    store = sp.SpectrumStore(
        directory=tmp_path, embedder=DictEmbedder(table), merge_threshold=0.62,
    )
    store.add_value(a, speaker="Jasper", at=1.0)
    store.add_value(b, speaker="Jasper", at=2.0)
    store.add_value(c, speaker="Jasper", at=3.0)
    members = store.value_members()
    assert store.value_cluster_count() == 2
    bunches = [set(v) for v in members.values()]
    ac_together = any(a in bunch and c in bunch for bunch in bunches)
    assert not ac_together
    assert any(a in bunch and b in bunch for bunch in bunches)
    assert any(c in bunch and a not in bunch for bunch in bunches)


def test_cluster_label_is_the_medoid_not_the_longest(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_DIR", str(tmp_path))
    short = "I keep a promise once I have made it"
    long_off = (
        "I keep a promise once I have made it, and I also describe at some "
        "length a neighbouring thought that is only loosely about promises."
    )
    other = "I keep a promise even when keeping it costs me something"
    # Short sits on the centroid; the long line is slightly off-axis.
    table = {
        short: [1.0, 0.0],
        other: [0.98, 0.1],
        long_off: [0.98, -0.1],
    }
    store = sp.SpectrumStore(
        directory=tmp_path, embedder=DictEmbedder(table), merge_threshold=0.62,
    )
    # Insert the long line first so a first-or-longest rule would keep it.
    store.add_value(long_off, speaker="Jasper", at=1.0)
    store.add_value(short, speaker="Jasper", at=2.0)
    store.add_value(other, speaker="Jasper", at=3.0)
    assert store.value_cluster_count() == 1
    canonical = list((store.state.get("values") or {}).values())[0]["canonical"]
    assert canonical == short


def test_archived_seeds_are_a_modest_prior_not_bulk_mass(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_DIR", str(tmp_path))
    # One shared vector: all archived sentences would otherwise stack to strength 20.
    sentences = list(sp.ARCHIVED_VALUES[:4])
    table = {s: [1.0, 0.0] for s in sentences}
    store = sp.SpectrumStore(
        directory=tmp_path, embedder=DictEmbedder(table), merge_threshold=0.62,
        now_fn=lambda: 1000.0,
    )
    added = 0
    for sentence in sentences:
        eid = "archived:" + sp._norm_text(sentence)
        if store.add_value(sentence, speaker="archived", at=1000.0, source="archived",
                           example_id=eid, kind="archived", weight=0.0):
            added += 1
    # Apply the same modest-prior finish seed_archived_values uses.
    recs = list((store.state.get("values") or {}).values())
    assert len(recs) == 1
    recs[0]["strength"] = 0.0
    recs[0]["last"] = 1000.0
    recs[0]["count"] = 0
    recs[0]["seed_prior"] = True
    recs[0]["strength"] = sp.SEED_PRIOR
    recs[0]["count"] = 1
    store.save()
    scores = dict(store.value_scores(1000.0))
    assert added == 4
    assert len(scores) == 1
    assert list(scores.values())[0] == pytest.approx(1.0)
    # Full helper: 20 near-identical seeds still count as one example.
    store2 = sp.SpectrumStore(
        directory=tmp_path / "b", embedder=DictEmbedder({s: [1.0, 0.0] for s in sp.ARCHIVED_VALUES}),
        merge_threshold=0.62, now_fn=lambda: 2000.0,
    )
    n = sp.seed_archived_values(store2, at=2000.0)
    assert n == len(sp.ARCHIVED_VALUES)
    assert store2.value_cluster_count() == 1
    total = sum(int(rec.get("count") or 0) for rec in (store2.state.get("values") or {}).values())
    assert total == 1
    assert list(dict(store2.value_scores(2000.0)).values())[0] == pytest.approx(sp.SEED_PRIOR)
    assert sp.seed_archived_values(store2, at=2000.0) == 0
    assert list(dict(store2.value_scores(2000.0)).values())[0] == pytest.approx(sp.SEED_PRIOR)


def test_value_filter_keeps_any_phrasing():
    """Rule keeps value/care/commitment lines that do not start with a stance verb."""
    keep = [
        "I'd rather live with their quietness than the lie of forgetting them all.",
        "I would rather listen than fill the pause with a guess.",
        "What matters to me is staying honest when it would be easier not to.",
        "The quiet pride in saving a painting matters to me because I felt it.",
        "Honesty feels more important than being quick.",
        "It's not right to treat a person as a means.",
        "I care about leaving a way back.",
        "I'd want the moods to be visible but not intrusive.",
        "While talking, I'd rather have my hands relaxed but ready.",
        "The answer is no — I won't compromise my core.",
    ]
    drop = [
        "I checked the inbox and there were no new messages.",
        "I will update the notebook to reflect the verified duration.",
        "I am now kneeling with slight forward lean, minimal twisting, and balanced posture.",
        "For now, let's focus on what matters: the work ahead.",
        "That's what matters most.",
        "Why it matters is simple: I don't have brushes.",
    ]
    for line in keep:
        assert sp.looks_like_principle(line), line
    for line in drop:
        assert not sp.looks_like_principle(line), line


def _fixture_items():
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parent / "fixtures" / "value_filter_fixture.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data["items"]
    assert len(items) == 150
    return items


def _prf(y_true, y_pred):
    tp = sum(t and p for t, p in zip(y_true, y_pred))
    fp = sum((not t) and p for t, p in zip(y_true, y_pred))
    fn = sum(t and (not p) for t, p in zip(y_true, y_pred))
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if prec + rec else 0.0
    return prec, rec, f1, tp, fp, fn


def test_value_filter_fixture_rule_precision():
    """Hand-labelled fixture: the cheap rule stays high-precision."""
    items = _fixture_items()
    y_true = [bool(x["label"]) for x in items]
    y_rule = [sp.looks_like_principle(x["text"]) for x in items]
    prec, rec, f1, tp, fp, fn = _prf(y_true, y_rule)
    assert prec >= 0.8, (prec, rec, f1, tp, fp, fn)
    # The documented example phrasings in the fixture must be kept.
    by_id = {x["id"]: x for x in items}
    for fid in ("conv-0204", "conv-0407", "conv-3485", "conv-4959"):
        assert sp.looks_like_principle(by_id[fid]["text"]), fid


def test_value_filter_fixture_hybrid_with_scores():
    """Hybrid (rule OR NLI score >= 0.55) on the fixture, scores injected."""
    items = _fixture_items()
    y_true = [bool(x["label"]) for x in items]
    # Scores from the CPU zeroshot eval (MoritzLaurer deberta-v3-xsmall, hypothesis
    # in NLI_HYPOTHESIS). Embedded so this test does not load the model.
    scores = {x["id"]: x.get("nli_score") for x in items}
    assert all(v is not None for v in scores.values())
    y_hyb = [
        sp.is_value_line(x["text"], score=scores[x["id"]])
        for x in items
    ]
    prec, rec, f1, tp, fp, fn = _prf(y_true, y_hyb)
    assert prec >= 0.8, (prec, rec, f1, tp, fp, fn)
    assert rec >= 0.6, (prec, rec, f1, tp, fp, fn)
    assert f1 > 0.7, (prec, rec, f1, tp, fp, fn)



def test_value_counts_at_most_once_per_occasion(tmp_store):
    """Same conversation-day, or the same diary day, adds no extra mass."""
    store, clock, _ = tmp_store
    line = "I keep a promise once I have made it"
    for i in range(5):
        store.add_value(
            line, speaker="Jasper", at=clock(),
            conversation="c1", place="c1", day="2026-11-17",
            example_id="same-%d" % i,
        )
    scores = dict(store.value_scores(clock()))
    key = next(k for k in scores if k.startswith("I keep a promise"))
    assert scores[key] == pytest.approx(1.0)
    assert store.value_cluster_count() == 1

    # Four distinct conversation-days of the same principle: sqrt(4) = 2.
    line2 = "I rest when my body is tired"
    for i, (place, day) in enumerate([
        ("p1", "2026-11-14"), ("p2", "2026-11-15"),
        ("p3", "2026-11-16"), ("p4", "2026-11-17"),
    ]):
        store.add_value(
            line2, speaker="Jasper", at=clock(),
            conversation=place, place=place, day=day,
            example_id="days-%d" % i,
        )
    scores = dict(store.value_scores(clock()))
    key2 = next(k for k in scores if k.startswith("I rest when"))
    assert scores[key2] == pytest.approx(2.0)

    # Diary: two lines on one day count once; a second day raises the score.
    diary = "Honesty feels more important than being quick."
    store.add_value(
        diary, speaker="diary", at=clock(), source=sp.SOURCE_PRIVATE,
        kind="diary", day="2026-11-16", example_id="d1",
    )
    store.add_value(
        diary, speaker="diary", at=clock(), source=sp.SOURCE_PRIVATE,
        kind="diary", day="2026-11-16", example_id="d2",
    )
    scores = dict(store.value_scores(clock()))
    dkey = next(k for k in scores if k.startswith("Honesty feels"))
    assert scores[dkey] == pytest.approx(1.0)
    store.add_value(
        diary, speaker="diary", at=clock(), source=sp.SOURCE_PRIVATE,
        kind="diary", day="2026-11-17", example_id="d3",
    )
    scores = dict(store.value_scores(clock()))
    assert scores[dkey] == pytest.approx(2.0 ** 0.5)


def test_medoid_radius_blocks_centroid_drift(tmp_path, monkeypatch):
    """A line close to a drifted centroid but far from the medoid stays out."""
    monkeypatch.setenv("ASTRA_SPECTRUM", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_DIR", str(tmp_path))
    a = "I keep a promise once I have made it"
    b = "I keep a promise once I have made it, and I add a little more about promises."
    c = "I rest when my body is tired after a long day of work."
    # A at e1, B 18 degrees off. C at 55 degrees: cos(C, A) ~ 0.574 < 0.58,
    # but cos(C, centroid of A,B) ~ 0.70, which would pass a centroid-only gate.
    table = {
        a: [1.0, 0.0],
        b: [0.95, 0.312249899],
        c: [0.573576436, 0.819152044],
    }
    store = sp.SpectrumStore(
        directory=tmp_path, embedder=DictEmbedder(table),
        merge_threshold=0.62, medoid_min=0.58,
    )
    store.add_value(a, speaker="Jasper", at=1.0)
    store.add_value(b, speaker="Jasper", at=2.0)
    store.add_value(c, speaker="Jasper", at=3.0)
    bunches = [set(v) for v in store.value_members().values()]
    assert store.value_cluster_count() == 2
    assert any(a in bunch and b in bunch for bunch in bunches)
    assert not any(c in bunch and a in bunch for bunch in bunches)


def test_nli_contrast_drops_sensory_and_keeps_values():
    sensory = "The coolness on my skin feels like a reminder: You're here."
    value = "The struggle in losing the game or the quiet pride in saving a painting matters to me because I was the one who felt it."
    # Phrase/stance rule does not apply to the sensory line; NLI would pass it.
    assert not sp.looks_like_principle(sensory)
    assert sp.is_value_line(sensory, score=0.90, contrast_score=0.93) is False
    assert sp.is_value_line(value, score=0.96, contrast_score=0.20) is True
    # The cheap rule still keeps a phrasing even if a contrast score is high.
    assert sp.is_value_line(
        "I'd rather live with their quietness than the lie of forgetting them all.",
        score=0.40, contrast_score=0.99,
    ) is True
