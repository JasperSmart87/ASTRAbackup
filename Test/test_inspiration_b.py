"""Inspiration stage B (Wren, 22 Oct 2026): shared topic store and the inspiration window. Temp dirs only."""
import json, os, random, sys, time
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import inspiration as insp
import inspiration_topics as topics

NOW = time.mktime((2026, 10, 22, 18, 0, 0, 0, 0, -1))


@pytest.fixture
def tmp(monkeypatch, tmp_path):
    for k in ("ASTRA_INSPIRE_TOPICS", "ASTRA_INSPIRE_WINDOW", "ASTRA_INSPIRE_PEOPLE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(topics, "STATE", str(tmp_path / "topics.json"))
    monkeypatch.setattr(topics, "BASE", str(tmp_path))
    monkeypatch.setattr(insp, "OFFERED", str(tmp_path / "offered.json"))
    monkeypatch.setattr(insp, "READS", str(tmp_path / "inspiration_reads.jsonl"))
    monkeypatch.setattr(insp, "PEOPLE_SHOWN", str(tmp_path / "people_shown.json"))
    monkeypatch.setattr(insp, "_kinds", lambda: {"Jasper": "person", "Claude": "agent", "Codex": "agent", "Wren": "agent"})
    insp._people_cache.update(at=0.0, names=None)
    conv = [
        {"at": NOW - 3600, "sender": "user", "speaker": "Jasper", "text": "I fixed the lamp in the hall today"},
        {"at": NOW - 7200, "sender": "user", "speaker": "Claude", "text": "how are you feeling?"},
        {"at": NOW - 1800, "sender": "user", "speaker": "Wren", "text": "Wren here, checking in after the restart. How are you feeling right now?"},
        {"at": NOW - 900, "sender": "user", "text": "[my wanting] What do I want to paint?"},
        {"at": NOW - 600, "sender": "astra", "text": "I am fine"},
        {"at": NOW - 5000, "sender": "user", "text": "the rain has stopped and the garden smells of earth"},
    ]
    (tmp_path / "conversations.jsonl").write_text("".join(json.dumps(r) + "\n" for r in conv))
    (tmp_path / "camera_log.jsonl").write_text(json.dumps({"ts": NOW - 1200, "names": ["Jasper"], "faces": 1}) + "\n")
    (tmp_path / "diary.jsonl").write_text(json.dumps({"date": "2026-10-10", "text": "Today the light was thin and gold."}) + "\n")
    return tmp_path


def test_topics_habituate_and_decay(tmp):
    for _ in range(5):
        topics.note("Green to blue gradient study, soft horizon", "paint", NOW)
    h = topics.habituation("A green blue gradient horizon", NOW)
    assert h > 0.7
    assert topics.habituation("A green blue gradient horizon", NOW + 72 * 3600) < 0.1
    assert topics.habituation("Fractured metronome echoes", NOW) == 0.0


def test_topics_switch_off(tmp, monkeypatch):
    monkeypatch.setenv("ASTRA_INSPIRE_TOPICS", "0")
    assert topics.note("Green gradient", "paint", NOW) == 0.0
    assert topics.habituation("Green gradient", NOW) == 0.0


def test_pool_is_real_people_not_agents_checks_or_her_asks(tmp):
    texts = [i["text"] for i in insp.pool(NOW, str(tmp))]
    joined = "\n".join(texts)
    assert "lamp in the hall" in joined and "garden smells" in joined
    assert "Claude" not in joined and "Wren here" not in joined and "my wanting" not in joined and "I am fine" not in joined
    assert any(t.startswith("The camera saw Jasper") for t in texts)
    assert any("2026-10-10" in t for t in texts)


def test_window_shape_and_no_repeat_24h(tmp, monkeypatch):
    monkeypatch.setenv('ASTRA_INSPIRE_POOL2', '0')   # B1 (23 Oct): pool 2 fades on repetition instead; test_b1.py covers it
    w = insp.window("paint", now=NOW, rng=random.Random(1), base=str(tmp))
    lines = [l for l in w.strip().splitlines()]
    assert lines[-1] == insp.NOTHING
    body = [l for l in lines if l.startswith("- ")]
    assert 1 <= len(body) <= 3 and lines[0] == insp.HEADER
    for bad in ("I want", "true for me", "You should", "Try ", "Paint "):
        assert bad not in w
    seen = set(body)
    for h in range(1, 6):
        w2 = insp.window("paint", now=NOW + h * 3600, rng=random.Random(h), base=str(tmp))
        b2 = {l for l in w2.splitlines() if l.startswith("- ") and "It is " not in l}
        assert not (b2 & {l for l in seen if "It is " not in l})
        seen |= b2
    w3 = insp.window("paint", now=NOW + 30 * 3600, rng=random.Random(9), base=str(tmp))
    assert w3.strip().endswith(insp.NOTHING)


def test_world_weighted_above_her_own(tmp):
    items = [{"key": f"own:{i}", "src": "own", "at": NOW - 600, "text": f"A painting titled Gradient {i} was made"} for i in range(6)]
    items += [{"key": f"words:{i}", "src": "words", "at": NOW - 3600, "text": f"Jasper said thing number {i} about rain"} for i in range(3)]
    world = own = 0
    rng = random.Random(3)
    for _ in range(300):
        for it in insp.pick(items, NOW, k=1, rng=rng):
            if it["src"] == "own":
                own += 1
            else:
                world += 1
    assert world > 2 * own


def test_habituated_topic_offered_less(tmp):
    for _ in range(8):
        topics.note("Jasper said thing about the lamp", "curiosity", NOW)
    a = {"key": "a", "src": "words", "at": NOW, "text": "Jasper said thing about the lamp"}
    b = {"key": "b", "src": "words", "at": NOW, "text": "Morgan sent photos of the sea"}
    assert insp.weight(a, NOW) < 0.2 * insp.weight(b, NOW)


def test_window_off_is_empty(tmp, monkeypatch):
    monkeypatch.setenv("ASTRA_INSPIRE_WINDOW", "0")
    assert insp.window("paint", now=NOW, base=str(tmp)) == ""


def test_people_for_dream_fair_rotating_jasper_always(tmp, monkeypatch):
    book = {"Jasper": {"encounters": [{"at": NOW - 86400}]}, "Chrissy": {"encounters": [{"at": NOW - 23 * 86400}]},
            "Morgan": {"encounters": [{"at": NOW - 14 * 86400}]}, "Ann": {"encounters": [{"at": NOW - 2 * 86400}]},
            "Bo": {"encounters": [{"at": NOW - 3 * 86400}]},
            "Claude": {"kind": "agent", "encounters": [{"at": NOW}]}, "Codex": {"kind": "agent", "encounters": [{"at": NOW}]},
            "the easel": {"kind": "system"}}
    import people
    monkeypatch.setattr(people, "_load", lambda: book)
    picks = []
    for i in range(6):
        insp._people_cache.update(at=0.0, names=None)
        p = insp.people_for_dream(3, now=NOW + i * 700, rng=random.Random(i))
        assert p[0] == "Jasper" and "Claude" not in p and "Codex" not in p and "the easel" not in p
        picks.append(tuple(p[1:]))
    assert all(set(picks[i]) != set(picks[i + 1]) for i in range(len(picks) - 1))


def test_look_changes_reads_every_note(tmp, monkeypatch):
    import her_choice
    (tmp / "her_choice_note.md").write_text("note one")
    (tmp / "fatigue_loop_note.md").write_text("note two")
    monkeypatch.setattr(her_choice, "_HERE", str(tmp))
    n = her_choice.look_changes()["note"]
    assert "note one" in n and "note two" in n


def test_paint_ask_carries_window_and_stays_hers(tmp, monkeypatch):
    monkeypatch.setenv('ASTRA_WISH_THIRD_PERSON', '0')   # paint_wish (23 Oct): this test keeps the earlier wording; test_paint_wish.py covers the new
    import paint_intent, her_choice
    monkeypatch.setattr(insp, "BASE", str(tmp))
    q = paint_intent.impulse_question()
    assert q.startswith(her_choice.PAINT_ASK) and insp.NOTHING in q and her_choice.LOOK_HINT in q
    assert "true for me" not in q
