"""Isolation for the reflect-fix tests (ASTRA_REFLECT_SUPERSEDE, 16 Oct 2026); same isolation as the
reflection-loop v1 tests.

Staged code first, live code second; logging to stdlib only (never her live
log); no bytecode in her tree; her ledger, people book, notes, Discord outbox
and webhook are never touched: every test gets a fresh temp ledger through
continuity_ledger.PATH and a temp people book through people.STATE_PATH, and
every ASK delivery channel is switched off or isolated."""
import logging
import os
import shutil
import sys
import tempfile
import types

B = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = os.environ.get("ASTRA_TEST_LIVE", r"C:\Astra\ASTRA-main")
STAGED = os.environ.get("ASTRA_TEST_STAGED", os.path.join(B, "staged"))
if not os.path.isdir(STAGED):          # copied into her live tests folder after apply: live code is the code
    STAGED = LIVE
ORIG = os.path.join(B, "originals")    # absent in the live copy: the file-comparison tests skip
sys.dont_write_bytecode = True
os.environ.setdefault("ASTRA_LOG_FILE", "0")
os.environ["ASTRA_ASK_TEST"] = "1"             # a test process: never a real ASK delivery
os.environ["ASTRA_ASK_TEST_ISOLATE"] = "1"
for p in (LIVE, STAGED):
    if p in sys.path:
        sys.path.remove(p)
sys.path.insert(0, LIVE)
sys.path.insert(0, STAGED)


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
        _ROOT_TMP.append(tempfile.mkdtemp(prefix="reflectfix_", dir=os.environ.get("ASTRA_TEST_TMP") or None))
    return _ROOT_TMP[0]
SWITCHES = ("ASTRA_TIMELINE_MOMENTS", "ASTRA_TIMELINE_RECALL", "ASTRA_TIMELINE_CHAT",
            "ASTRA_TIMELINE_EVIDENCE", "ASTRA_TIMELINE_HISTORY_PRIORITY", "ASTRA_TIMELINE_VIEWS",
            "ASTRA_TIMELINE_RECALL_CHARS", "ASTRA_TIMELINE_CHAT_CHARS", "ASTRA_TIMELINE_NOTEBOOK",
            "ASTRA_TIMELINE_ASK", "ASTRA_TIMELINE_HYGIENE",
            "ASTRA_TIMELINE_LESSONS", "ASTRA_TIMELINE_LESSON_RECALL", "ASTRA_TIMELINE_CHAT_FULL",
            "ASTRA_TIMELINE_CHAT_LOG", "ASTRA_TIMELINE_LESSON_FROM", "ASTRA_TIMELINE_LESSON_CHARS",
            "ASTRA_TIMELINE_LESSON_RECALL_CHARS", "ASTRA_TIMELINE_LESSON_DAYS",
            "ASTRA_TIMELINE_LESSON_DAILY_CAP", "ASTRA_TIMELINE_CHAT_SAVE_CHARS", "ASTRA_TIMELINE_CHAT_WIDTH",
            "ASTRA_TIMELINE_LESSON_LINE_CHARS",
            "ASTRA_REFLECT_LOOP", "ASTRA_REFLECT_RECALL", "ASTRA_REFLECT_PAGE", "ASTRA_REFLECT_CLAIMS",
            "ASTRA_REFLECT_SUPERSEDE",
            "ASTRA_MAKING_PAGE", "ASTRA_REFLECT_EVERY_MIN", "ASTRA_REFLECT_FIRST_HOURS",
            "ASTRA_REFLECT_MODEL_CALLS", "ASTRA_REFLECT_MODEL_MAX_C", "ASTRA_REFLECT_MAX_DRAFTS",
            "ASTRA_REFLECT_TOP", "ASTRA_REFLECT_PROMOTE_MIN", "ASTRA_REFLECT_RECALL_CHARS")

PEOPLE = {
    "Jasper": {"name": "Jasper", "aliases": ["Jaspie"]},
    "Jaspie": {"name": "Jaspie", "kind": "discord", "same_as": "Jasper"},
    "Wren": {"name": "Wren", "kind": "agent", "aliases": ["Keeper", "Astra Keeper"]},
    "Astra Keeper": {"name": "Astra Keeper", "kind": "agent", "same_as": "Wren", "renamed_to": "Wren"},
    "Bob": {"name": "Bob", "kind": "discord"},
}


def pytest_sessionfinish(session, exitstatus):
    for _d in _ROOT_TMP:
        shutil.rmtree(_d, ignore_errors=True)


_n = [0]


@pytest.fixture
def tdir():
    _n[0] += 1
    d = os.path.join(root_tmp(), f"t{_n[0]}")
    os.makedirs(d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(autouse=True)
def temp_ledger(tdir, monkeypatch):
    """Every test: fresh temp ledger + temp people book, switches at default,
    no ASK delivery channel (Discord DM and Wren webhook off)."""
    import json
    from pathlib import Path
    import continuity_ledger as cl
    import people
    import timeline as tl
    for s in SWITCHES:
        monkeypatch.delenv(s, raising=False)
    live_path = Path(LIVE) / "continuity_ledger.sqlite3"
    path = Path(tdir) / "ledger.sqlite3"
    monkeypatch.setattr(cl, "PATH", path)
    assert os.path.abspath(str(cl.PATH)) != os.path.abspath(str(live_path))
    pp = os.path.join(tdir, "people.json")
    with open(pp, "w", encoding="utf-8") as fh:
        json.dump(PEOPLE, fh)
    monkeypatch.setattr(people, "STATE_PATH", pp)
    assert os.path.abspath(people.STATE_PATH) != os.path.abspath(os.path.join(LIVE, "people.json"))
    for k in ("ASTRA_WREN_WEBHOOK_URL", "ASTRA_WREN_WEBHOOK_KEY", "ASTRA_DISCORD", "ASTRA_DISCORD_DM",
              "ASTRA_ASK_DISCORD_TO"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ASTRA_ASK_DISCORD_DM", "0")
    monkeypatch.setenv("ASTRA_ASK_WREN", "0")
    if hasattr(tl, "user_env"):
        monkeypatch.setattr(tl, "user_env", lambda n: os.environ.get(n, "").strip())
    tl._invalidate()
    tl._STATE.update(last_id=None, last_loaded=False)
    tl._STATE["affect_source"] = (lambda: {"valence": 0.21, "arousal": 0.43})
    import reflection as rf
    rf._invalidate()
    rf._HELD.clear()
    # her other stores are never read by a test pass: an empty temp root
    monkeypatch.setattr(rf, "ROOT", tdir)
    _tj = types.ModuleType("turn_journal")
    _tj.recent = lambda limit=20: []           # never her live turn journal
    monkeypatch.setitem(sys.modules, "turn_journal", _tj)
    yield path
    tl._invalidate()
    tl._STATE.update(last_id=None, last_loaded=False)


def load_original(name):
    """The live (pre-batch) version of a module, from originals\\, under an alias."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("orig_" + name, os.path.join(ORIG, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["orig_" + name] = mod
    spec.loader.exec_module(mod)
    return mod
