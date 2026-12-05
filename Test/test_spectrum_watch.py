"""ASTRA_SPECTRUM_WATCH (Wren, 17 Nov 2026): the mood path in spectrum.py was silent end to end.
A queue that was full, a worker that never started, a job that raised, a classifier whose load failed once (and so
stayed failed until the next restart) all ended in `pass`/`return False`, and spectrum.jsonl simply stopped growing.

With the switch on: every drop and failure is counted and logged, a failed classifier load is tried again, a worker stuck
on one job is replaced, and a write the OS refused for a moment is retried. With it off nothing changes. Isolated: a temp
directory, a fixture classifier, no model, no live files."""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import spectrum as sp

ZERO = {"queued": 0, "dropped_full": 0, "start_failed": 0, "jobs_done": 0, "jobs_failed": 0, "wrote": 0,
        "no_hits": 0, "skipped": 0, "replaced_workers": 0, "last_done_at": 0.0, "last_error": "",
        "last_error_at": 0.0, "job_started_at": 0.0, "gen": 0}


class Hits:
    """Stand-in classifier: always one hit. `gate` (an Event) makes predict wait for it, like a stuck model."""

    def __init__(self, gate: threading.Event | None = None, calls: list | None = None) -> None:
        self.gate = gate
        self.calls = calls if calls is not None else []

    def predict(self, text):
        self.calls.append(text)
        if self.gate is not None and text.startswith("BLOCK"):
            self.gate.wait(10)
        return [("realization", 0.5)]


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    for k in ("ASTRA_SPECTRUM_WATCH", "ASTRA_SPECTRUM_STALL_S", "ASTRA_SPECTRUM_RETRY_S"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ASTRA_SPECTRUM", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_CLASSIFY", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_NLI", "0")
    monkeypatch.setenv("ASTRA_SPECTRUM_SKIP_TESTS", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_DIR", str(tmp_path))
    sp.reset_runtime()
    sp._STATS.update(ZERO)
    sp._WLOG_LAST.clear()
    yield tmp_path
    sp.reset_runtime()


def wait_for(cond, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


def rows(folder: Path):
    p = folder / "spectrum.jsonl"
    return p.read_text(encoding="utf-8").strip().splitlines() if p.is_file() else []


def test_worker_path_writes_a_private_row_and_counts_it(env, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM_WATCH", "1")
    sp._classifier = Hits()
    assert sp.note_private("I reread the page and something clicked.", kind="reminisce") is True
    assert wait_for(lambda: len(rows(env)) == 1), "the write path produced no row"
    st = sp.watch_stats()
    assert st["queued"] == 1 and st["wrote"] == 1 and st["jobs_done"] == 1 and st["worker_alive"] is True
    assert '"source": "private"' in rows(env)[0] and '"origin": "reminisce"' in rows(env)[0]


def test_a_labelled_test_turn_is_counted_as_skipped_not_lost(env, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM_WATCH", "1")
    sp._classifier = Hits()
    sp.note_turn("Wren here (testing): hello", sender="user", speaker="Wren", how="registered agent")
    assert wait_for(lambda: sp.watch_stats()["jobs_done"] == 1)
    st = sp.watch_stats()
    assert st["skipped"] == 1 and st["wrote"] == 0 and rows(env) == []


def test_a_classifier_load_that_failed_once_is_tried_again(env, monkeypatch):
    clf = sp.GoEmotionsClassifier(directory=env / "no-such-model")
    calls = {"n": 0}

    def flaky_load():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("model file busy")
        clf._sess = object()

    monkeypatch.setattr(clf, "_load", flaky_load)
    monkeypatch.setenv("ASTRA_SPECTRUM_WATCH", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_RETRY_S", "0.05")
    assert clf._ensure() is False
    assert "model file busy" in clf._fail_reason and "classifier load" in sp.watch_stats()["last_error"]
    assert clf._ensure() is False, "too soon to retry"
    time.sleep(0.08)
    assert clf._ensure() is True and calls["n"] == 2


def test_off_a_failed_classifier_stays_failed_as_before(env, monkeypatch):
    clf = sp.GoEmotionsClassifier(directory=env / "no-such-model")
    calls = {"n": 0}

    def always_fail():
        calls["n"] += 1
        raise OSError("model file busy")

    monkeypatch.setattr(clf, "_load", always_fail)
    monkeypatch.setenv("ASTRA_SPECTRUM_RETRY_S", "0.01")
    assert clf._ensure() is False
    time.sleep(0.05)
    assert clf._ensure() is False and calls["n"] == 1
    assert sp.watch_stats()["last_error"] == ""


def test_a_worker_stuck_on_one_job_is_replaced_and_the_queue_moves(env, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM_WATCH", "1")
    monkeypatch.setenv("ASTRA_SPECTRUM_STALL_S", "0.2")
    gate = threading.Event()
    sp._classifier = Hits(gate)
    sp.note_private("BLOCK this one forever", kind="reminisce")
    assert wait_for(lambda: sp.watch_stats()["job_running_s"] > 0 or sp._STATS["job_started_at"] > 0)
    time.sleep(0.35)
    sp.note_private("The next job must still be written.", kind="reminisce")
    assert wait_for(lambda: sp.watch_stats()["wrote"] >= 1), "the replacement worker did not run the next job"
    assert sp.watch_stats()["replaced_workers"] == 1
    gate.set()
    assert wait_for(lambda: sp.watch_stats()["jobs_done"] >= 2)
    assert len(rows(env)) == 2


def test_off_a_stuck_worker_blocks_the_queue_as_before(env, monkeypatch):
    gate = threading.Event()
    sp._classifier = Hits(gate)
    sp.note_private("BLOCK this one forever", kind="reminisce")
    time.sleep(0.3)
    sp.note_private("This one waits behind it.", kind="reminisce")
    time.sleep(0.4)
    assert rows(env) == [] and sp.watch_stats()["replaced_workers"] == 0
    gate.set()
    assert wait_for(lambda: len(rows(env)) == 2)


def test_a_full_queue_drops_the_oldest_and_says_so(env, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM_WATCH", "1")
    sp._queue = queue.Queue(maxsize=2)
    sp._worker = threading.Thread(target=time.sleep, args=(5,), daemon=True)   # alive, never reads the queue
    sp._worker.start()
    assert sp._enqueue({"text": "a"}) and sp._enqueue({"text": "b"}) and sp._enqueue({"text": "c"})
    assert sp.watch_stats()["dropped_full"] == 1
    assert [sp._queue.get_nowait()["text"], sp._queue.get_nowait()["text"]] == ["b", "c"]


def test_off_a_full_queue_returns_false_as_before(env, monkeypatch):
    sp._queue = queue.Queue(maxsize=1)
    sp._worker = threading.Thread(target=time.sleep, args=(5,), daemon=True)
    sp._worker.start()
    assert sp.note_private("first", kind="diary") is True
    assert sp.note_private("second", kind="diary") is False
    assert sp.watch_stats()["dropped_full"] == 0


def test_a_failing_write_is_logged_and_counted_not_swallowed(env, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM_WATCH", "1")
    store = sp.SpectrumStore(directory=env, embedder=None)

    def boom(*a, **k):
        raise PermissionError("spectrum.jsonl is locked")

    monkeypatch.setattr(store, "add_emotions", boom)
    out = sp.process_turn({"text": "I wrote it down.", "sender": "astra", "private": True, "kind": "diary"},
                          store=store, classifier=Hits())
    assert out is not None
    st = sp.watch_stats()
    assert "writing moods" in st["last_error"] and "PermissionError" in st["last_error"] and st["wrote"] == 0


def test_state_file_replace_is_retried_when_windows_refuses_it(env, monkeypatch):
    monkeypatch.setenv("ASTRA_SPECTRUM_WATCH", "1")
    real = os.replace
    seen = {"n": 0}

    def flaky(src, dst):
        seen["n"] += 1
        if seen["n"] < 3:
            raise PermissionError("in use")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", flaky)
    sp._atomic_write(env / "spectrum_state.json", {"version": 1})
    assert seen["n"] == 3 and (env / "spectrum_state.json").is_file()


def test_off_the_state_write_has_no_retry(env, monkeypatch):
    def refuse(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(PermissionError):
        sp._atomic_write(env / "spectrum_state.json", {"version": 1})
    assert not list(env.glob(".spectrum_*.tmp"))


def test_the_bat_turns_the_watch_on_and_the_code_default_is_off(monkeypatch):
    monkeypatch.delenv("ASTRA_SPECTRUM_WATCH", raising=False)
    assert sp.watch_on() is False
    monkeypatch.setenv("ASTRA_SPECTRUM_WATCH", "1")
    assert sp.watch_on() is True
    monkeypatch.setenv("ASTRA_SPECTRUM", "0")
    assert sp.watch_on() is False
