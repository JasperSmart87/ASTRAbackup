"""Watching the dashboard wrote to her ledger, and then destroyed it.

Live 2026-09-02 21:34:08:

  [CONTINUITY] ledger unreadable (PermissionError: [Errno 13] Permission
  denied: astra_workspace/continuity/ledger.json); preserved at
  ledger.json.unreadable-1788381248 before continuing with an empty ledger

The writer is fine and there is no second OS process. The READ path wrote:

  glassmind.py      ledger.update_from_project(project, claims=claims)
  continuity.py       data = self.load()
  continuity.py       self.save(data)     <- tempfile + fsync + os.replace
  glassmind.py      data = ledger.load()  <- re-opens what replace published

So a read-only /state poll performed a durable write, three browser pollers
collided, and on Windows os.replace against an open handle is
PermissionError. Up to 200 events were renamed aside and the run continued
empty, because a page was being watched.

The reader's own comment already named the risk -- "a transient sharing
violation while another process writes is enough to trigger it" -- and
emptied the ledger anyway.
"""
from __future__ import annotations

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

continuity = pytest.importorskip("continuity")


@pytest.fixture
def led(tmp_path):
    c = continuity.ContinuityLedger(str(tmp_path))
    os.makedirs(os.path.dirname(c.path), exist_ok=True)
    io.open(c.path, "w", encoding="utf-8").write(json.dumps(
        {"events": [{"n": i} for i in range(200)], "active_obligation": None}))
    return c


PROJECT = {"title": "t", "history": []}


# ------------------------------------------------------------- a read is a read
def test_persist_false_does_not_touch_the_file(led):
    before = os.stat(led.path).st_mtime_ns
    body = io.open(led.path, encoding="utf-8").read()
    led.update_from_project(PROJECT, claims=[], persist=False)
    assert os.stat(led.path).st_mtime_ns == before, "a read wrote"
    assert io.open(led.path, encoding="utf-8").read() == body


def test_persist_false_still_answers(led):
    got = led.update_from_project(PROJECT, claims=[], persist=False)
    kept = led.update_from_project(PROJECT, claims=[], persist=True)
    assert got == kept, "the obligation is derived either way"


def test_the_default_still_writes(led):
    """Every other caller relies on this. Only the state view opts out."""
    led.update_from_project(PROJECT, claims=[])
    data = json.load(io.open(led.path, encoding="utf-8"))
    assert "updated_ts" in data
    assert len(data["events"]) == 200, "and keeps her events"


def test_only_the_state_view_opts_out():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    hits = []
    for name in ("activate.py", "dream.py", "omega_bridge.py", "continuity.py",
                 "glassmind.py"):
        src = io.open(os.path.join(root, name), encoding="utf-8").read()
        for ln in src.splitlines():
            if "update_from_project(" in ln and "def " not in ln:
                hits.append((name, "persist=False" in ln))
    assert hits, "no callers found -- re-check this test"
    optouts = [n for n, off in hits if off]
    assert optouts == ["glassmind.py"], optouts


def test_glassmind_reads_without_writing():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = io.open(os.path.join(root, "glassmind.py"), encoding="utf-8").read()
    seg = src[src.index("obligation = ("):][:600]
    assert "persist=False" in seg
    assert "A state view is a READ" in seg


# --------------------------------------- a locked file is not a corrupt file
def test_a_transient_read_failure_is_retried_not_taken_as_corruption(led, monkeypatch):
    real = io.open
    state = {"n": 0}

    def flaky(path, *a, **k):
        if str(path) == led.path and state["n"] < 2:
            state["n"] += 1
            raise PermissionError(13, "Permission denied")
        return real(path, *a, **k)

    monkeypatch.setattr(continuity, "open", flaky, raising=False)
    import builtins
    monkeypatch.setattr(builtins, "open", flaky)
    data = led.load()
    assert state["n"] == 2, "it should have retried"
    assert len(data.get("events") or []) == 200, "her events survived"
    assert not [p for p in os.listdir(os.path.dirname(led.path))
                if "unreadable" in p], "nothing was renamed aside"


def test_a_read_that_keeps_failing_still_degrades_rather_than_raising(led, monkeypatch):
    """A cycle must not die here -- that part of the design stands."""
    import builtins
    real = io.open

    def always(path, *a, **k):
        if str(path) == led.path:
            raise PermissionError(13, "Permission denied")
        return real(path, *a, **k)

    monkeypatch.setattr(builtins, "open", always)
    data = led.load()
    assert isinstance(data, dict)
    assert data.get("events") == []


def test_a_missing_file_is_not_retried(led, monkeypatch):
    """No ledger yet on a fresh workspace is expected, not a lock."""
    import builtins
    real = io.open
    tries = {"n": 0}

    def gone(path, *a, **k):
        if str(path) == led.path:
            tries["n"] += 1
            raise FileNotFoundError(2, "No such file")
        return real(path, *a, **k)

    monkeypatch.setattr(builtins, "open", gone)
    assert led.load().get("events") == []
    assert tries["n"] == 1, "a missing file should not be waited on"
