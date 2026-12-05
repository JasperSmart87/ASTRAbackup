"""Isolation for the C1-loop v2 tests (ASTRA_OBLIGATION_UNSTICK_V2, 16 Oct 2026).

Staged code first, live code second; logging to stdlib only (never her live
log); no bytecode in her tree. Every test gets its own temp workspace, so her
continuity ledger, claim_stuck.json, paper and runs are never read or written.
The temp root is created LAZILY (first test that needs it), never at import:
importing this file (e.g. by a pytest run that is killed mid-way) leaves
nothing behind. research_request is an in-memory stub."""
import json
import logging
import os
import shutil
import sys
import tempfile
import types

B = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
LIVE = os.environ.get("ASTRA_TEST_LIVE", r"C:\Astra\ASTRA-main")
STAGED = os.environ.get("ASTRA_TEST_STAGED", os.path.join(B, "staged"))
if not os.path.isdir(STAGED):          # copied into her live tests folder after apply
    STAGED = LIVE
sys.dont_write_bytecode = True
os.environ.setdefault("ASTRA_LOG_FILE", "0")
for p in (LIVE, STAGED):
    while p in sys.path:
        sys.path.remove(p)
sys.path.insert(0, LIVE)
sys.path.insert(0, STAGED)

LOGGED = []


class _L(logging.LoggerAdapter):
    def process(self, msg, kwargs):
        LOGGED.append(str(msg))
        return msg, kwargs

    def warn(self, msg, *a, **k):
        self.warning(msg, *a, **k)

    def banner(self, msg, *a, **k):
        self.info(msg, *a, **k)


logging.getLogger("test").setLevel(logging.DEBUG)
_log = types.ModuleType("log")
_log.get_logger = lambda name="t": _L(logging.getLogger("test." + str(name)), {})
sys.modules["log"] = _log
_sl = types.ModuleType("silent_log")
_sl.note = lambda *a, **k: None
_sl.note_catch = lambda *a, **k: None
sys.modules["silent_log"] = _sl

import pytest  # noqa: E402

_ROOT = []
SWITCHES = ("ASTRA_OBLIGATION_UNSTICK", "ASTRA_OBLIGATION_UNSTICK_V2",
            "ASTRA_OBLIGATION_PARK_AFTER", "ASTRA_STATUS_NUDGE_AFTER",
            "ASTRA_RECORD_WS_ROOT")


def root_tmp():
    if not _ROOT:
        _ROOT.append(tempfile.mkdtemp(prefix="c1loop2_",
                                      dir=os.environ.get("ASTRA_TEST_TMP") or None))
    return _ROOT[0]


def pytest_sessionfinish(session, exitstatus):
    for d in _ROOT:
        shutil.rmtree(d, ignore_errors=True)


def fixture(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as fh:
        return json.load(fh)


_n = [0]


@pytest.fixture
def ws(monkeypatch):
    """A fresh temp workspace; switches cleared; research gated and closed;
    the in-memory 'shown obligation' registry emptied."""
    _n[0] += 1
    d = os.path.join(root_tmp(), f"t{_n[0]}")
    os.makedirs(d)
    for s in SWITCHES:
        monkeypatch.delenv(s, raising=False)
    rr = types.ModuleType("research_request")
    rr.gated = lambda: True
    rr.is_open = lambda: False
    monkeypatch.setitem(sys.modules, "research_request", rr)
    import continuity
    if hasattr(continuity, "_SHOWN"):
        continuity._SHOWN.clear()
    LOGGED.clear()
    assert not os.path.abspath(d).lower().startswith(os.path.abspath(LIVE).lower() + os.sep)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def load_staged_arbiter():
    import importlib.util
    path = os.path.join(STAGED, "astra_v4", "arbiter.py")
    spec = importlib.util.spec_from_file_location("staged_arbiter_v2", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["staged_arbiter_v2"] = mod
    spec.loader.exec_module(mod)
    return mod
