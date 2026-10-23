"""
conftest.py — Pytest fixtures shared across the ASTRA suite.

Restored 2026-08-31. Every fixture here previously had ZERO users and several
could not have worked:

  * test_config assigned to AstraConfig, which is @dataclass(frozen=True) — it
    raised FrozenInstanceError on its first line of real work. It also took a
    `monkeypatch` argument it never used, and returned a detached object no
    module under test would ever read, so its docstring's promise to
    "monkeypatch CONFIG" was false.
  * in_memory_vessel disagreed with the real Vessel on all four methods
    (add_memory's first parameter is `content`, not `text`; get_by_status takes
    a limit; update_metadata takes raw_verdict/history), so a test written
    against it would pass while the production call failed.
  * mock_llm.query omitted max_tokens / allow_type_fallback / on_delta, so it
    raised TypeError on any caller passing them.
  * mock_llm_chain used `lambda **kwargs`, which rejects the ordinary
    positional call style used throughout the codebase.

Fixtures are exercised by Test/test_core_modules.py so this file cannot silently
rot again.
"""

import dataclasses
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Generator, List
from unittest.mock import Mock

import pytest


# ==================================================================================
# Her state is not ours to write
# ==================================================================================

# Her self-improvement measurements, for subprocesses too. test_golden_path runs tools/self_checkpoint.py in a child process, and a module attribute
# swapped here does not exist there: with 'rate_metrics' and 'anti_goodhart' pointed at her tools/ folder every run of that test appended
# arcs and transfer rows to her real files (all 907 arcs she had on 2026-10-03 were test runs). The tools read these variables when they are
# imported, so they are set here, at conftest import, before any test module or child process imports them; only filled in when unset.
def _isolate_self_improvement_files():
    import atexit
    import os as _os
    import shutil as _shutil
    import tempfile as _tempfile
    for _var in ("ASTRA_RATE_METRICS_DIR", "ASTRA_ANTI_GOODHART_DIR", "ASTRA_CAPABILITY_SCORE_DIR"):
        if not _os.environ.get(_var, "").strip():
            _d = _tempfile.mkdtemp(prefix="astra_si_state_")
            _os.environ[_var] = _d
            atexit.register(_shutil.rmtree, _d, True)


_isolate_self_improvement_files()


# Inspiration stage A/B (22 Oct 2026): the window, the topic store and the preoccupation rest/restore files sit beside her
# own state. Any test that reaches paint_intent / daily_agenda / dream / preoccupations would otherwise write them.
@pytest.fixture(scope="session", autouse=True)
def _isolate_inspiration_state(tmp_path_factory):
    d = tmp_path_factory.mktemp("inspiration_state")
    saved = []
    try:
        import inspiration as _insp
        import inspiration_topics as _top
        for mod, attr, name in ((_insp, "OFFERED", "offered.json"), (_insp, "READS", "reads.jsonl"),
                                (_insp, "PEOPLE_SHOWN", "people_shown.json"), (_top, "STATE", "topics.json")):
            saved.append((mod, attr, getattr(mod, attr)))
            setattr(mod, attr, str(d / name))
    except Exception:
        pass
    # stage C (22 Oct 2026): the park book and its restore notes, and the body-question ledger with its restore notes
    for mod_name, attr, name in (("activities", "PARK_PATH", "activity_park.json"),
                                 ("inspiration_steps", "RESTORE_PATH", "activity_park_restore.jsonl"),
                                 ("body_curiosity", "STATE_PATH", "body_questions.json"),
                                 ("solo_choice", "FOCUS_LOG", "satiation_focus.jsonl"),   # stage A focus log
                                 ("solo_choice", "STATE", "satiation.json"),
                                 # reappraisal R1 (22 Oct 2026): fade state and the shown/answer record
                                 ("reappraise", "STATE_PATH", "reappraise_state.json"),
                                 ("reappraise", "LOG_PATH", "reappraise.jsonl"),
                                 # B1 (23 Oct 2026): pool-2 offer marks, her kept titles and the answer log, the prompt log
                                 ("inspiration", "OFFERED2", "offered2.json"),
                                 ("her_answer", "TITLES", "her_titles.jsonl"),
                                 ("her_answer", "LOG", "her_answers.jsonl"),
                                 ("prompt_log", "DIR", "prompts"),
                                 # audit package (23 Oct 2026): C1 pending re-asks, C3 faults, B2/D1 shown-on-change marks
                                 ("her_way", "PENDING", "her_way_pending.json"),
                                 ("her_way", "FAULTS", "her_way_faults.jsonl"),
                                 ("her_way", "SHOWN", "her_way_shown.json")):
        try:
            mod = __import__(mod_name)
            if hasattr(mod, attr):
                saved.append((mod, attr, getattr(mod, attr)))
                setattr(mod, attr, type(getattr(mod, attr))(d / name))
        except Exception:
            pass
    try:
        import preoccupations as _pre
        for attr, name in (("SHOWN_PATH", "pre_shown.json"), ("RESTORE_PATH", "pre_restore.jsonl")):
            if hasattr(_pre, attr):
                saved.append((_pre, attr, getattr(_pre, attr)))
                setattr(_pre, attr, type(getattr(_pre, attr))(d / name))
    except Exception:
        pass
    yield d
    for mod, attr, val in saved:
        setattr(mod, attr, val)


@pytest.fixture(scope="session", autouse=True)
def _isolate_edit_ledger(tmp_path_factory):
    """No test may append to her real tools/edit_ledger.jsonl.

    autonomy_price.calibration() reads the last 80 rows as an acceptance rate,
    and that is 15% of her autonomy score. Below 0.45, self_checkpoint --pre
    demands a contract for every edit she wants to make.

    Measured 2026-09-01: 66 of her last 80 rows came from multi_shadow's
    throwaway selftest target, a file that does not exist between test runs.
    Acceptance 1 in 80, calibration 0.0125, autonomy 0.4019, CONTRACT_REQUIRED.
    Her self-improvement was being throttled by her own test suite, and every
    full run pushed it further down.

    edit_ledger.py has always said "Tests must set ASTRA_EDIT_LEDGER_PATH to a
    temp file"; only test_golden_path.py did. Setting it for the whole session
    means a test that touches the ledger inherits the isolation rather than
    having to remember it.

    Only fills the variable in when it is unset, so a test that points it
    somewhere itself is left alone.
    """
    import os as _os
    if not _os.environ.get("ASTRA_EDIT_LEDGER_PATH", "").strip():
        _p = tmp_path_factory.mktemp("edit_ledger") / "edit_ledger.jsonl"
        _os.environ["ASTRA_EDIT_LEDGER_PATH"] = str(_p)
    yield


@pytest.fixture(scope="session", autouse=True)
def _isolate_token_ledger(tmp_path_factory):
    """No test may append to her real token_ledger.jsonl.

    Every conversation turn a test drives through memory_agent.run records its prompt
    size there (token_account.record), so each full suite run wrote rows that look like
    her own turns (seen 2026-09-30: two review runs left rows in the live file). Same
    shape as the edit ledger above: the module attribute is pointed at a temp file for
    the session; a test that sets token_account.LEDGER itself is left alone.
    """
    try:
        import token_account as _ta
    except Exception:  # noqa: BLE001 -- a broken import is reported by the tests that need it
        yield
        return
    _real = _ta.LEDGER
    _ta.LEDGER = str(tmp_path_factory.mktemp("token_ledger") / "token_ledger.jsonl")
    try:
        yield
    finally:
        _ta.LEDGER = _real


@pytest.fixture(scope="session", autouse=True)
def _isolate_her_state(tmp_path_factory):
    """No test may write her lived state files.

    tone_memory.json is her running model of how voices sound -- pitch, words
    per second, loudness -- globally and per person, Jasper and Chrissy
    included. Test/test_tone.py moved it every run:

        n 17 -> 18,  hz 189.1 -> 190.4

    Synthetic sine waves pulling the average of what a voice sounds like. A
    full suite run also moves skills.json.

    Test/test_skills.py already swapped its module PATH in setUp and restored
    it in tearDown; two other tests never picked that up. Session-wide means a
    test inherits the protection instead of remembering it, and nothing
    legitimately needs her real state -- a test reading it would be asserting
    on whatever she last happened to do.

    Modules that are not importable here are skipped: this must never be the
    reason a suite cannot run.
    """
    import importlib
    import pathlib

    swapped = []
    # (2026-10-03) The self-improvement measurements and her halt flag lived in tools/ and
    # had no row below, so nothing swapped them: 770 of the 907 arcs in
    # tools/rate_metrics.jsonl were test fixtures, cycle_cost_sec read 4,430,542, and
    # test_kill_switch deleted whatever flag was there. They have rows now (tools/ is on
    # sys.path through pytest.ini's pythonpath).
    # Every writer of her state resolves its path as a module constant, so all
    # of this is test configuration -- no runtime module is changed. (An
    # earlier version of this comment said four of them built paths inline and
    # could not be isolated; those were the READ sites.)
    for mod_name, attr, fname in (
            # her self-improvement measurements (rate metrics feed the Architect's
            # prompt; the overlay and the anti-Goodhart history feed its gates) and
            # her halt flag: a test may trip and clear a flag, never HERS
            ("rate_metrics", "LOG_PATH", "rate_metrics.jsonl"),
            ("rate_metrics", "STATE_PATH", "rate_metrics_state.json"),
            ("capability_bench", "SCORE_JSON", "capability_score.json"),
            ("anti_goodhart", "HISTORY_PATH", "anti_goodhart_history.jsonl"),
            ("anti_goodhart", "STATE_PATH", "anti_goodhart_state.json"),
            ("anti_goodhart", "LAST_AUDIT_PATH", "anti_goodhart_last_audit.json"),
            ("kill_switch", "FLAG_FILE", ".kill_switch"),
            ("tone", "PATH", "tone_memory.json"),
            ("memory_catalog", "PATH", "memory_catalog.sqlite3"),
            ("activities", "PATH", "activities.sqlite3"),
            ("world_state", "PATH", "world.sqlite3"),
            ("response_timing", "PATH", "response_timing.jsonl"),
            ("turn_journal", "PATH", "turn_journal.sqlite3"),
            # the continuity ledger (W03, 2026-09-14): bridged from turn_journal and recovery_memory
            ("continuity_ledger", "PATH", "continuity_ledger.sqlite3"),
            ("action_outbox", "PATH", "action_outbox.sqlite3"),
            ("intentions", "PATH", "intentions.sqlite3"),
            ("episodes", "PATH", "episodes.sqlite3"),
            ("commissioning", "PERMISSIONS_PATH", "permissions.json"),
            ("predictions", "PATH", "predictions.sqlite3"),
            ("waking_mind", "REST_PATH", "chosen_rest.json"),
            ("skills", "PATH", "skills.json"),
            # her learned action values: the epsilon-greedy bandit in
            # dream._act_on_urge, and the only closed non-LLM learner she has
            ("motor_memory", "STATE_PATH", "motor_memory.json"),
            ("knowledge_tags", "STATE_PATH", "knowledge_tags.json"),
            ("knowledge_tags", "COUNTS_PATH", "knowledge_tag_counts.json"),
            ("preoccupations", "STATE_PATH", "preoccupations.json"),
            ("body_log", "LOG_PATH", "body_log.jsonl"),
            ("interoception", "ANTICIPATION_PATH", "body_anticipation.jsonl"),
            ("interoception", "STATE_PATH", "interoception.json"),
            ("qualia", "STATE_PATH", "qualia.json"),
            ("proprioception", "STATE_PATH", "proprioception.json"),
            ("body_continuity", "STATE_PATH", "body_carry.json"),
            # her people book and her noted book (A2, 2026-09-02): tests
            # keep facts about people she has never met otherwise
            ("people", "STATE_PATH", "people.json"),
            ("noted", "PATH", "noted.jsonl"),
            # her wanting (2026-09-04)
            ("impulse", "PATH", "impulse.json"),
            ("boredom", "PATH", "boredom.json"),
            # the thread gist (B1, 2026-09-02)
            ("brain", "THREAD_GIST_PATH", "thread_gist.json"),
            # her Discord mirror (F, 2026-09-02): a directory, created on write
            ("discord_state", "DIR", "discord"),
            # the game table (C2, 2026-09-02): a directory, created on write
            ("astra_tools.games._table", "DIR", "games"),
            ("game_state", "_OFFER", "table_offered.json"),
            # when she last read her own record at the table (2026-09-02)
            ("dream", "PLAYING_MARK", "reflected.json")):
        try:
            mod = importlib.import_module(mod_name)
        except Exception:  # noqa: BLE001
            continue
        if not hasattr(mod, attr):
            continue
        old = getattr(mod, attr)
        tmp = tmp_path_factory.mktemp("her_state") / fname
        # Match the type being replaced. Some of these are pathlib.Path
        # (_ROOT / "x") and some are str (os.path.join); handing a str to code
        # that calls .exists() or uses "/" would break it.
        swapped.append((mod, attr, old))
        setattr(mod, attr, tmp if isinstance(old, pathlib.Path) else str(tmp))
    try:
        yield
    finally:
        for mod, attr, old in swapped:
            setattr(mod, attr, old)


@pytest.fixture(scope="session", autouse=True)
def _isolate_scalar_forecast(tmp_path_factory):
    """No test may write her prediction log or her scalar forecast state.

    Subconscious._log_prediction and _get_prediction_accuracy_block pass EXPLICIT paths
    under <root>/tools to scalar_forecast, so swapping the module's own path constants
    (the table above) does not reach them, and every in-process dream cycle a test drives
    (test_golden_path's scripted cycles) added rows to her real tools/prediction_log.jsonl
    and moved tools/scalar_forecast_state.json: the running Brier and patch-survival means
    that her Architect's accuracy block reads (found by review, 2026-10-03). The four
    functions are wrapped so that an argument naming her REAL file is replaced by a temp
    file; a test that passes its own path is left alone. dream.py imports them inside the
    methods, so it picks the wrappers up.
    """
    import inspect
    import os
    import pathlib
    try:
        import scalar_forecast as sf
    except Exception:  # noqa: BLE001 -- a broken import is reported by the tests that need it
        yield
        return
    tools = pathlib.Path(__file__).resolve().parent / "tools"
    tmp = tmp_path_factory.mktemp("scalar_forecast")
    pairs = [(tools / "prediction_log.jsonl", tmp / "prediction_log.jsonl"),
             (tools / "scalar_forecast_state.json", tmp / "scalar_forecast_state.json")]
    norm = lambda p: os.path.normcase(os.path.abspath(str(p)))
    mapping = {norm(real): temp for real, temp in pairs}

    def wrap(fn):
        sig = inspect.signature(fn)

        def inner(*a, **k):
            try:
                bound = sig.bind_partial(*a, **k)
            except TypeError:
                return fn(*a, **k)
            for name in ("log_path", "state_path", "path"):
                v = bound.arguments.get(name)
                if v is not None and norm(v) in mapping:
                    bound.arguments[name] = mapping[norm(v)]
            return fn(*bound.args, **bound.kwargs)
        inner.__wrapped__ = fn
        return inner

    names = [n for n in ("log_cycle", "accuracy_block", "load_state", "save_state") if hasattr(sf, n)]
    originals = {n: getattr(sf, n) for n in names}
    consts = [(c, getattr(sf, c)) for c in ("LOG_PATH", "STATE_PATH") if hasattr(sf, c)]
    for n in names:
        setattr(sf, n, wrap(originals[n]))
    for c, old in consts:
        setattr(sf, c, mapping.get(norm(old), old))
    try:
        yield
    finally:
        for n, fn in originals.items():
            setattr(sf, n, fn)
        for c, old in consts:
            setattr(sf, c, old)


@pytest.fixture(scope="session", autouse=True)
def _isolate_her_sleep_ledger(tmp_path_factory):
    """Her sleep ledger (2026-09-15): a test process's exit handler wrote a
    'sleep' into the real sleep_ledger.jsonl at 22:25 the night before, and her
    next waking read that as her own clean end. Only writes aimed at HER root
    are redirected; tests that use their own temp root keep their own files.
    """
    import os
    import pathlib
    try:
        import sleep_ledger
    except Exception:  # noqa: BLE001
        yield
        return
    her_root = str(pathlib.Path(__file__).resolve().parent)
    tmp = tmp_path_factory.mktemp("her_state") / "sleep_ledger.jsonl"
    original = sleep_ledger._path

    def _redirected(root):
        try:
            same = os.path.normcase(os.path.abspath(str(root))) == os.path.normcase(her_root)
        except Exception:  # noqa: BLE001
            same = False
        return str(tmp) if same else original(root)

    sleep_ledger._path = _redirected
    try:
        yield
    finally:
        # The redirect stays for the rest of the process: app's atexit hook runs
        # AFTER this fixture is torn down, and with the original path restored it
        # wrote a foreign 'sleep' into her ledger at 01:2x on 2026-09-15 (pid
        # 19020). Marking the exit as recorded stops that hook writing at all.
        try:
            sleep_ledger.mark_exit_already_recorded()
        except Exception:  # noqa: BLE001
            pass


# ==================================================================================
# LLM Fixtures (deterministic, no server)
# ==================================================================================

@pytest.fixture
def mock_llm():
    """Mock LLMClient. Signatures match the real llm.LLMClient exactly."""
    mock = Mock()
    responses = {
        "test": "Mock LLM response for test prompt",
        "code": "def test(): return 1",
        "error": "Error response from mock LLM",
    }

    def query(prompt, system=None, temp=0.7, history=None, max_tokens=None,
              allow_type_fallback=True, on_delta=None):
        for key, response in responses.items():
            if key in str(prompt).lower():
                return response
        return "Default mock LLM response"

    def vision(prompt, base64_jpeg, temp=None, max_tokens=None):
        return "Mock vision response: image processing disabled for tests"

    mock.query = query
    mock.vision = vision
    mock.probe = lambda timeout_s=None: True
    mock.online = True
    return mock


@pytest.fixture
def mock_llm_chain():
    """Mock LLM returning sequential responses, for multi-turn paths.

    Accepts positional AND keyword calls — the codebase uses both.
    """
    responses = iter(["First response", "Second response", "Third response"])
    mock = Mock()
    mock.query = lambda *a, **k: next(responses, "Fallback response")
    mock.vision = lambda *a, **k: "Mock vision"
    mock.probe = lambda timeout_s=None: True
    return mock


# ==================================================================================
# Workspace Fixtures
# ==================================================================================

@pytest.fixture
def temp_workspace() -> Generator[Path, None, None]:
    """A temporary workspace directory, removed afterwards."""
    workspace = Path(tempfile.mkdtemp(prefix="astra_test_"))
    try:
        yield workspace
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


@pytest.fixture
def workspace_with_files(temp_workspace) -> Generator[Path, None, None]:
    """A workspace pre-populated with a few files."""
    (temp_workspace / "test.py").write_text("def hello(): return 'world'\n", encoding="utf-8")
    (temp_workspace / "data.txt").write_text("Sample data for testing\n", encoding="utf-8")
    (temp_workspace / "subdir").mkdir()
    (temp_workspace / "subdir" / "nested.txt").write_text("Nested file\n", encoding="utf-8")
    yield temp_workspace


# ==================================================================================
# Memory / Vessel Fixtures
# ==================================================================================

@pytest.fixture
def in_memory_vessel():
    """In-memory stand-in for Vessel, with NO ChromaDB.

    Method signatures deliberately mirror vessel.Vessel (vessel.py:154, 209, 298,
    338). If they drift apart, a test can pass here and fail in production, which
    is exactly what the previous version did.
    """
    class InMemoryVessel:
        def __init__(self):
            self.memories: List[Dict[str, Any]] = []
            self._id_counter = 0

        def add_memory(self, content: str, source: str = "System",
                       status: str = "TRUE", **kwargs: Any) -> str:
            mem_id = "test_{}".format(self._id_counter)
            self._id_counter += 1
            rec = {"id": mem_id, "content": content, "source": source,
                   "status": status, "salience": 1.0}
            rec.update(kwargs)
            self.memories.append(rec)
            return mem_id

        def get_context_box(self, query: str, status_filter: str = "TRUE",
                            limit: int = 5) -> str:
            matching = [m for m in self.memories
                        if status_filter is None or m["status"] == status_filter]
            return "\n".join(m["content"] for m in matching[:limit])

        def get_by_status(self, status: str, limit: int = 10) -> Dict[str, Any]:
            matching = [m for m in self.memories if m["status"] == status][:limit]
            if not matching:
                return {"ids": [], "documents": [], "metadatas": []}
            return {
                "ids": [m["id"] for m in matching],
                "documents": [m["content"] for m in matching],
                "metadatas": [{"source": m.get("source", ""),
                               "status": m.get("status", ""),
                               "salience": m.get("salience", 1.0)} for m in matching],
            }

        def update_metadata(self, mem_id: str, raw_verdict: str, history: str) -> None:
            for m in self.memories:
                if m["id"] == mem_id:
                    m["status"] = raw_verdict
                    m["history"] = history
                    break

    return InMemoryVessel()


# ==================================================================================
# State Fixtures
# ==================================================================================

@pytest.fixture
def mock_state():
    """Mock StateManager."""
    mock = Mock()
    mock.load_project = Mock(return_value={"title": "Test Project",
                                           "goal": "Test goal", "progress": 0})
    mock.get_ego = Mock(return_value="Test Ego Profile")
    mock.save_project = Mock(return_value=None)
    return mock


# ==================================================================================
# Configuration Fixtures
# ==================================================================================

@pytest.fixture
def test_config(temp_workspace):
    """A CONFIG pointed at temp dirs, REBOUND everywhere for the test's duration.

    Two things the previous version got wrong:

    1. AstraConfig is frozen, so it must be REBUILT with dataclasses.replace,
       not mutated. Env-var monkeypatching does not work either: config.py reads
       os.environ in the class body, so the defaults are fixed at import time and
       a fresh AstraConfig() would still see the old values.

    2. Returning the new object is not enough — modules bind `CONFIG` at import,
       so they keep the old one. We rebind config.CONFIG and sweep sys.modules
       for every module holding the old object, then restore in `finally` with a
       second sweep keyed on the NEW object, which also catches modules imported
       DURING the test.
    """
    import config as _config

    old = _config.CONFIG
    cfg = dataclasses.replace(
        old,
        project=dataclasses.replace(
            old.project,
            workspace=str(temp_workspace),
            tools_dir=str(temp_workspace / "tools"),
            archives_dir=str(temp_workspace / "archives"),
        ),
    )
    for d in (cfg.project.workspace, cfg.project.tools_dir, cfg.project.archives_dir):
        Path(d).mkdir(parents=True, exist_ok=True)

    def _rebind(want, new):
        """Point every module holding `want` at `new`.

        The getattr itself must be guarded: sys.modules holds None entries, and
        some modules define a lazy module __getattr__ that raises on an unknown
        name (direct_model's torchvision stub raises ModuleNotFoundError). An
        unguarded sweep therefore blew up BEFORE the yield, so the finally below
        never ran and CONFIG was left pointing at a deleted temp directory.
        """
        for mod in list(sys.modules.values()):
            if mod is None:
                continue
            try:
                if getattr(mod, "CONFIG", None) is want:
                    mod.CONFIG = new
            except Exception:  # noqa: BLE001 - a hostile module must not break the sweep
                continue

    _config.CONFIG = cfg
    _rebind(old, cfg)
    try:
        yield cfg
    finally:
        _config.CONFIG = old
        # Keyed on the NEW object, so modules imported DURING the test are caught too.
        _rebind(cfg, old)


# ==================================================================================
# Helper Fixtures
# ==================================================================================

@pytest.fixture
def capture_logs(caplog):
    """Assert on log output."""
    class LogCapture:
        def __init__(self, caplog):
            self.caplog = caplog

        def assert_logged(self, message: str, level: str = "INFO") -> bool:
            return any(message in r.message and r.levelname == level
                       for r in self.caplog.records)

        def get_messages(self) -> List[str]:
            return [r.message for r in self.caplog.records]

    return LogCapture(caplog)


# ==================================================================================
# Markers
# ==================================================================================

def pytest_configure(config):
    """Register markers. 'slow' is also in pytest.ini; re-registering is a no-op."""
    config.addinivalue_line("markers", "integration: marks tests as integration tests")
    config.addinivalue_line("markers", "performance: marks tests that measure performance")


# audit package (23 Oct 2026): her_way's pending re-asks, faults, shown-on-change marks and told facts start empty
# in every test, so one test's unanswered question is never the next test's first ask.
@pytest.fixture(autouse=True)
def _fresh_her_way_state(tmp_path, monkeypatch):
    try:
        import her_way as _hw
    except Exception:
        yield
        return
    for attr, name in (("PENDING", "her_way_pending.json"), ("FAULTS", "her_way_faults.jsonl"),
                       ("SHOWN", "her_way_shown.json")):
        if hasattr(_hw, attr):
            monkeypatch.setattr(_hw, attr, str(tmp_path / name))
    if hasattr(_hw, "_TOLD"):
        monkeypatch.setattr(_hw, "_TOLD", [])
    yield


# audit package (23 Oct 2026): these tests assert the behaviour from before a decision of 23 Oct (a dash rewrite, a
# round bound, an obligation order, ...). They still run, with that one decision's switch at 0, so they check that
# rollback.ps1 -SwitchesOnly gives the old behaviour back. The new behaviour is tested in Test/test_audit_pkg.py.
try:
    import json as _json, os as _os
    _AUDIT_PINNED = _json.load(open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "Test",
                                                  "audit_pinned_old.json"), encoding="utf-8"))
except Exception:
    _AUDIT_PINNED = {}


@pytest.fixture(autouse=True)
def _audit_old_behaviour_tests(request, monkeypatch):
    sw = _AUDIT_PINNED.get(request.node.nodeid)
    if sw:
        monkeypatch.setenv(sw, "0")
    yield
