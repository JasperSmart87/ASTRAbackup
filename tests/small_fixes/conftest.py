"""Isolation for the small-fixes tests (16 Oct). Temp only.

Staged modules are loaded from staged\\ and the pre-batch modules from
originals\\ under their own aliases; everything else they import comes from her
live tree, read-only. Logging goes to stdlib (never her astra.log), no bytecode
is written, her ledger is never opened (continuity_ledger.PATH -> temp) and the
experiments book is fed synthetic rows only."""
import logging
import os
import shutil
import sys
import tempfile
import types

B = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the batch folder
if not os.path.isdir(os.path.join(B, "staged")):        # copied into her tests\small_fixes by APPLY
    B = os.environ.get("ASTRA_TEST_BATCH", r"C:\Astra\backups\20261016-0726-small-fixes")
LIVE = os.environ.get("ASTRA_TEST_LIVE", r"C:\Astra\ASTRA-main")
STAGED = os.path.join(B, "staged")
ORIG = os.path.join(B, "originals")
sys.dont_write_bytecode = True
os.environ["ASTRA_LOG_FILE"] = "0"
if LIVE in sys.path:
    sys.path.remove(LIVE)
sys.path.insert(0, LIVE)


class _L(logging.LoggerAdapter):
    def process(self, msg, kwargs):
        return msg, kwargs

    def warn(self, msg, *a, **k):
        self.warning(msg, *a, **k)

    def banner(self, msg, *a, **k):
        self.info(msg, *a, **k)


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
        _ROOT_TMP.append(tempfile.mkdtemp(prefix="sf_tests_"))
    return _ROOT_TMP[0]


def pytest_sessionfinish(session, exitstatus):
    for _d in _ROOT_TMP:
        shutil.rmtree(_d, ignore_errors=True)


def load(path, alias):
    import importlib.util
    spec = importlib.util.spec_from_file_location(alias, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _iso(monkeypatch, tmp_path_factory):
    for k in ("ASTRA_TIMELINE_EXP_RANK", "ASTRA_TOOLS_MENGER_FIX"):
        monkeypatch.delenv(k, raising=False)
    import continuity_ledger as cl
    d = tempfile.mkdtemp(dir=root_tmp())
    monkeypatch.setattr(cl, "PATH", __import__("pathlib").Path(d) / "ledger.sqlite3")
    import urllib.request

    def _blocked(*a, **k):
        raise RuntimeError("network blocked in tests")
    monkeypatch.setattr(urllib.request, "urlopen", _blocked)
    yield
