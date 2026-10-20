"""Isolation for the C1-loop tests (ASTRA_OBLIGATION_UNSTICK, 16 Oct 2026).

Staged code first, live code second; logging to stdlib only (never her live
log); no bytecode in her tree. Every test gets its own temp workspace, so her
continuity ledger, claim_stuck.json, next_step.json, paper and runs are never
read or written. research_request is replaced by an in-memory stub."""
import logging
import os
import shutil
import sys
import tempfile
import types

B = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = os.environ.get("ASTRA_TEST_LIVE", r"C:\Astra\ASTRA-main")
STAGED = os.environ.get("ASTRA_TEST_STAGED", os.path.join(B, "staged"))
if not os.path.isdir(STAGED):          # copied into her live tests folder after apply
    STAGED = LIVE
ORIG = os.path.join(B, "originals")    # absent in the live copy: comparison tests skip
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


logging.getLogger("test").setLevel(logging.DEBUG)   # INFO lines reach LOGGED too
_log = types.ModuleType("log")
_log.get_logger = lambda name="t": _L(logging.getLogger("test." + str(name)), {})
sys.modules["log"] = _log
_sl = types.ModuleType("silent_log")
_sl.note = lambda *a, **k: None
_sl.note_catch = lambda *a, **k: None
sys.modules["silent_log"] = _sl

import pytest  # noqa: E402

_ROOT_TMP = []


def root_tmp():
    """The session temp root, created on first use, never at import: a pytest
    run that only imports this file (or is killed before sessionfinish, like
    her 25 s self-score pass) leaves no empty folder behind."""
    if not _ROOT_TMP:
        _ROOT_TMP.append(tempfile.mkdtemp(prefix="c1loop_", dir=os.environ.get("ASTRA_TEST_TMP") or None))
    return _ROOT_TMP[0]
SWITCHES = ("ASTRA_OBLIGATION_UNSTICK", "ASTRA_OBLIGATION_PARK_AFTER",
            "ASTRA_STATUS_NUDGE_AFTER", "ASTRA_RECORD_WS_ROOT")


def pytest_sessionfinish(session, exitstatus):
    for _d in _ROOT_TMP:
        shutil.rmtree(_d, ignore_errors=True)


_n = [0]


@pytest.fixture
def ws(monkeypatch):
    """A fresh temp workspace; switches cleared; research gated and closed."""
    _n[0] += 1
    d = os.path.join(root_tmp(), f"t{_n[0]}")
    os.makedirs(d)
    for s in SWITCHES:
        monkeypatch.delenv(s, raising=False)
    rr = types.ModuleType("research_request")
    rr.gated = lambda: True
    rr.is_open = lambda: False
    monkeypatch.setitem(sys.modules, "research_request", rr)
    LOGGED.clear()
    assert not os.path.abspath(d).lower().startswith(os.path.abspath(LIVE).lower() + os.sep)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def load_original(rel):
    """The live (pre-batch) version of a module, from originals\\, under an alias."""
    import importlib.util
    path = os.path.join(ORIG, rel)
    name = "orig_" + rel.replace("\\", "_").replace("/", "_")[:-3]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def load_staged_arbiter():
    import importlib.util
    path = os.path.join(STAGED, "astra_v4", "arbiter.py")
    spec = importlib.util.spec_from_file_location("staged_arbiter", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["staged_arbiter"] = mod
    spec.loader.exec_module(mod)
    return mod
