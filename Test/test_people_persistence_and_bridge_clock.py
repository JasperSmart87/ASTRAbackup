"""Persistence and heartbeat evidence, using only temporary state."""
import importlib.util
import json
from pathlib import Path

import pytest


def _module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def people_book(tmp_path):
    module = _module("isolated_people_persistence", "people.py")
    module.STATE_PATH = str(tmp_path / "people.json")
    module.BASE = str(tmp_path)
    Path(module.STATE_PATH).write_text('{"old": {"name": "old"}}', encoding="utf-8")
    return module


@pytest.mark.parametrize("failure", ["mkstemp", "fsync", "replace"])
def test_failed_save_never_acknowledges_a_person_or_replaces_the_book(people_book, monkeypatch, failure):
    module = people_book
    before = Path(module.STATE_PATH).read_bytes()

    def denied(*args, **kwargs):
        raise OSError("temporary test failure")

    monkeypatch.setattr(module.tempfile if failure == "mkstemp" else module.os, failure, denied)
    with pytest.raises(OSError):
        module.register_discord("123456789", "new friend")
    assert Path(module.STATE_PATH).read_bytes() == before
    assert not list(Path(module.BASE).glob("*.tmp"))


def test_successful_save_uses_the_actual_book_parent(people_book, tmp_path, monkeypatch):
    parent = tmp_path / "relocated"
    parent.mkdir()
    people_book.STATE_PATH = str(parent / "people.json")
    actual_mkstemp = people_book.tempfile.mkstemp
    used_parents = []

    def record_temp(*args, **kwargs):
        used_parents.append(Path(kwargs["dir"]))
        return actual_mkstemp(*args, **kwargs)

    monkeypatch.setattr(people_book.tempfile, "mkstemp", record_temp)
    name = people_book.register_discord("123456789", "friend")
    assert json.loads(Path(people_book.STATE_PATH).read_text(encoding="utf-8"))[name]["platform_ids"]["discord"] == "123456789"
    assert used_parents == [parent]
    assert not list(parent.glob("*.tmp"))


@pytest.mark.parametrize("stamp", [101.0, float("inf"), float("-inf"), float("nan"), True, "broken", None, 0])
def test_invalid_or_future_beats_are_not_alive(monkeypatch, stamp):
    module = _module("isolated_discord_clock", "discord_state.py")
    monkeypatch.setattr(module, "bridge_beat", lambda: {"pid": 42, "ts": stamp})
    assert module.bridge_alive(now=100.0) is False


@pytest.mark.parametrize("now, alive", [(100.0, True), (110.0, True), (110.001, False), (float("inf"), False)])
def test_heartbeat_freshness_has_finite_past_bounds(monkeypatch, now, alive):
    module = _module("isolated_discord_clock", "discord_state.py")
    monkeypatch.setattr(module, "bridge_beat", lambda: {"pid": 42, "ts": 100.0})
    assert module.bridge_alive(now=now) is alive


def test_dashboard_uses_one_beat_and_reports_unknown_age(monkeypatch):
    module = _module("isolated_discord_clock", "discord_state.py")
    reads = []

    def beat():
        reads.append(True)
        return {"pid": 42, "ts": "broken"}

    monkeypatch.setattr(module, "bridge_beat", beat)
    for name in ["inbox", "channels", "new_messages", "queued", "outbox"]:
        monkeypatch.setattr(module, name, lambda: [])
    assert module.summary()["bridge"] == {"alive": False, "pid": 42, "age_s": None}
    assert len(reads) == 1
