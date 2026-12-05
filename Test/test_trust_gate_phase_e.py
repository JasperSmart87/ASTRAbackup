"""
Phase E: lock down the trust gate — the gatekeeper for recursive self-improvement.

Phase E hands ASTRA progressively more dangerous capabilities (eval-suite edits,
Architect-prompt edits, finally safety-gate edits) as her *trust level* climbs.
Trust level is derived purely from self_mod_history. A bug that miscomputes it —
or an expansion that auto-unlocks instead of merely proposing — would let her
modify safety-critical files before earning it. These tests pin both invariants:

  1. trust = floor(successful_mods / threshold); regressions never count.
  2. earned scope is granted through ONE auditable path: auto-approved into
     approved_whitelist.json with a logged AUTO-APPROVED line -- never silently,
     and never for a file that is missing or does not compile (those are HELD).

INVARIANT 2 CHANGED 2026-07-08 by Jasper's explicit authorization (Cowork
session): expansions previously only wrote a proposal and waited for him; he
directed "make it so they aren't held up by me", scope "everything, no
exceptions". The per-patch checkpoint/eval/rollback gate is unchanged. The
manual-proposal path still exists behind AUTO_APPROVE_EXPANSIONS=False and is
pinned below. These tests must not be removed without human review (mirrors the
risk-register mitigation for "SELF_IMPROVE patch breaks the safety harness").
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

@pytest.fixture(autouse=True)
def _fix175_gate_off(monkeypatch):
    """fix175: this file tests the legacy write path itself; the self-edit gate (ASTRA_SELF_EDIT_GATE,
    default on) holds these writes for Jasper and is covered by tests/test_fix175.py."""
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE", "0")



def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)

_FIXTURE_ROOT = None


@pytest.fixture(autouse=True)
def _source_fixture_only(tmp_path, monkeypatch):
    """Policy unit tests compile and read only their own temporary source."""
    global _FIXTURE_ROOT
    before_path = list(sys.path)
    before_modules = set(sys.modules)
    _FIXTURE_ROOT = tmp_path
    (tmp_path / "tools").mkdir(exist_ok=True)
    for name in ("continuity.py", "coping.py", "outcome.py", "brain.py"):
        (tmp_path / name).write_text("def fixture_value():\n    return 1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    yield
    _FIXTURE_ROOT = None
    sys.path[:] = before_path
    for name in set(sys.modules) - before_modules:
        file = getattr(sys.modules.get(name), "__file__", None)
        if file and Path(file).is_relative_to(tmp_path):
            sys.modules.pop(name, None)


def _load_self_checkpoint():
    p = os.path.join(HERE, "tools", "self_checkpoint.py")
    spec = importlib.util.spec_from_file_location("self_checkpoint_under_test", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    if _FIXTURE_ROOT is not None:
        m.PROJECT = _FIXTURE_ROOT
        m.__file__ = str(_FIXTURE_ROOT / "tools/self_checkpoint.py")
        m.SNAP_FILE = _FIXTURE_ROOT / "tools/.self_mod_snapshot.json"
        m.HISTORY_FILE = _FIXTURE_ROOT / "tools/self_mod_history.json"
        m._capability_score = lambda *a, **k: None
        m._rate_close = lambda *a, **k: None
    return m


def _write_history(sc, records, tmpdir):
    hp = Path(tmpdir) / "hist.json"
    hp.write_text(json.dumps(records), encoding="utf-8")
    sc.HISTORY_FILE = hp
    return hp


def _good(n):
    # B3: only author=="astra" positive deltas advance trust
    return [
        {"delta": 1.0, "description": f"m{i}", "author": "astra"}
        for i in range(n)
    ]


def test_trust_level_thresholds():
    sc = _load_self_checkpoint()
    thr = sc.TRUST_EXPANSION_THRESHOLD
    with tempfile.TemporaryDirectory() as td:
        for n, expected in [(0, 0), (2, 0), (thr, 1), (thr * 2, 2), (thr * 3, 3)]:
            _write_history(sc, _good(n), td)
            level, successful = sc._compute_trust_level()
            assert level == expected, f"{n} mods -> level {level}, expected {expected}"
            assert len(successful) == n


def test_current_real_state_is_trust_zero():
    # The live repo has 2 successful mods -> trust 0. Guards against an off-by-one
    # that would prematurely unlock capabilities at the project's actual state.
    sc = _load_self_checkpoint()
    with tempfile.TemporaryDirectory() as td:
        _write_history(sc, _good(2), td)
        level, _ = sc._compute_trust_level()
        assert level == 0


def test_regressions_do_not_count_toward_trust():
    sc = _load_self_checkpoint()
    thr = sc.TRUST_EXPANSION_THRESHOLD
    with tempfile.TemporaryDirectory() as td:
        mixed = _good(thr) + [{"delta": -0.5}, {"delta": -1.0}]  # 3 good + 2 regressions
        _write_history(sc, mixed, td)
        level, successful = sc._compute_trust_level()
        assert len(successful) == thr, "regressions must be excluded from successful mods"
        assert level == 1


def test_earning_a_level_auto_grants_and_logs():
    # Jasper-authorized behaviour (2026-07-08): earned levels grant directly into
    # approved_whitelist.json AND leave an AUTO-APPROVED audit line. Level 2 must
    # catch up both unlock slots (coping.py, outcome.py — self_eval is A1-denied).
    sc = _load_self_checkpoint()
    thr = sc.TRUST_EXPANSION_THRESHOLD
    with tempfile.TemporaryDirectory() as td:
        _write_history(sc, _good(thr * 2), td)          # level 2
        req = Path(td) / "whitelist_requests.txt"
        awl = Path(td) / "approved_whitelist.json"
        sc.WHITELIST_REQ = req
        sc.APPROVED_WL = awl
        assert sc.AUTO_APPROVE_EXPANSIONS is True
        sc._check_trust_expansion()
        assert awl.exists(), "earned scope must be granted into approved_whitelist.json"
        granted = {e["file"] for e in json.loads(awl.read_text(encoding="utf-8"))}
        assert granted == {"coping.py", "outcome.py"}, granted
        text = req.read_text(encoding="utf-8")
        assert text.count("AUTO-APPROVED") == 2, "every grant must leave an audit line"
        # Idempotency: a second pass grants nothing new.
        sc._check_trust_expansion()
        assert len(json.loads(awl.read_text(encoding="utf-8"))) == 2


def test_missing_or_broken_candidate_is_held_not_granted():
    # "No exceptions" still cannot grant a file that does not exist / compile --
    # it could not be safely patched anyway. It must be HELD with a logged reason.
    sc = _load_self_checkpoint()
    thr = sc.TRUST_EXPANSION_THRESHOLD
    with tempfile.TemporaryDirectory() as td:
        _write_history(sc, _good(thr), td)              # level 1
        req = Path(td) / "whitelist_requests.txt"
        awl = Path(td) / "approved_whitelist.json"
        sc.WHITELIST_REQ = req
        sc.APPROVED_WL = awl
        sc._EXPANSION_CANDIDATES = list(sc._EXPANSION_CANDIDATES[:5]) + ["no_such_file_xyz.py"]
        sc._check_trust_expansion()
        assert not awl.exists() or json.loads(awl.read_text(encoding="utf-8")) == []
        text = req.read_text(encoding="utf-8")
        assert "HELD (auto-approve): no_such_file_xyz.py" in text
        assert "file not found" in text


def test_manual_mode_escape_hatch_still_proposes():
    # Flipping AUTO_APPROVE_EXPANSIONS off must restore the original
    # propose-and-wait behaviour (pinned so the rollback path stays real).
    sc = _load_self_checkpoint()
    thr = sc.TRUST_EXPANSION_THRESHOLD
    with tempfile.TemporaryDirectory() as td:
        _write_history(sc, _good(thr), td)              # level 1
        req = Path(td) / "whitelist_requests.txt"
        awl = Path(td) / "approved_whitelist.json"
        sc.WHITELIST_REQ = req
        sc.APPROVED_WL = awl
        sc.AUTO_APPROVE_EXPANSIONS = False
        sc._check_trust_expansion()
        assert not awl.exists(), "manual mode must not grant"
        text = req.read_text(encoding="utf-8")
        assert "WHITELIST EXPANSION REQUEST" in text
        assert "To approve" in text


def test_no_expansion_proposal_at_trust_zero():
    sc = _load_self_checkpoint()
    with tempfile.TemporaryDirectory() as td:
        _write_history(sc, _good(2), td)                # level 0
        req = Path(td) / "whitelist_requests.txt"
        awl = Path(td) / "approved_whitelist.json"
        sc.WHITELIST_REQ = req
        sc.APPROVED_WL = awl
        sc._check_trust_expansion()
        assert not req.exists(), "no scope should be proposed before any level is earned"
        assert not awl.exists(), "no scope should be granted before any level is earned"


# ---------------------------------------------------------------------------
# Run 43: blind-eval guard -- an eval that ran 0 tests must refuse to judge.
# Live 2026-07-12: the A1 apprentice snapshot recorded pre_score 0.0 because
# the eval subprocess produced no JSON; with pre=0.0 a regression can never
# be detected (any post >= 0 commits blind).
# ---------------------------------------------------------------------------

def test_eval_unavailable_detects_zero_total():
    sc = _load_self_checkpoint()
    assert sc._eval_unavailable({"score": 0.0, "passed": 0, "total": 0})
    assert sc._eval_unavailable({})
    assert sc._eval_unavailable({"total": "garbage"})
    assert not sc._eval_unavailable({"score": 1.0, "passed": 367, "total": 367})
    assert not sc._eval_unavailable({"score": 0.0, "passed": 0, "total": 367})


def test_post_refuses_to_judge_blind(tmp_path):
    # cmd_post with a blind eval: no commit, no rollback, session left open.
    sc = _load_self_checkpoint()
    snap = tmp_path / ".self_mod_snapshot.json"
    source = sc._capture_source("continuity.py", False)
    (tmp_path / "continuity.py").write_text("def fixture_value():\n    return 2\n")
    source["owned_sha256"] = sc._bytes_sha((tmp_path / "continuity.py").read_bytes())
    snap.write_text(json.dumps({
        "description": "d", "target_file": "continuity.py",
        "pre_score": 0.0, "pre_commit": "abc", "use_git": True,
        "timestamp": "2026-07-12T13:56:56", "source_snapshot": source}), encoding="utf-8")
    sc.SNAP_FILE = snap
    sc._compile_all = lambda: (True, [])
    sc._run_eval = lambda: {"score": 0.0, "passed": 0, "total": 0, "error": "boom"}
    calls = []
    sc._rollback_to = lambda ref, use_git=True: calls.append(("rollback", ref))
    sc._git = lambda *a: calls.append(("git", a)) or (0, "")
    rc = sc.cmd_post()
    assert rc == 3, f"blind eval must return the hold code, got {rc}"
    # A4 noop check may call read-only git (show / rev-parse). Still ban
    # mutating ops and rollback.
    dangerous = []
    for c in calls:
        if c[0] == "rollback":
            dangerous.append(c)
        elif c[0] == "git":
            cmd = c[1][0] if c[1] else ""
            if cmd in ("commit", "reset", "checkout", "revert", "clean"):
                dangerous.append(c)
    assert dangerous == [], (
        f"blind eval must neither commit nor roll back: {dangerous}"
    )
    assert snap.exists(), "session must stay in flight for inspection"


def test_pre_refuses_to_open_blind_session(tmp_path):
    import shutil, subprocess
    # A real preflight requires a valid repository and all six pinned sources.
    # Only this temporary fixture is staged/committed, never the main checkout.
    manifest = json.loads((Path(HERE) / "tools/immutable_manifest.json").read_text())
    for pin in manifest["pins"]:
        destination = tmp_path / pin["file"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(HERE) / pin["file"], destination)
    (tmp_path / "tools/immutable_manifest.json").write_text(json.dumps(manifest))
    for args in (["init", "--quiet"], ["config", "user.name", "Blind gate fixture"],
                 ["config", "user.email", "fixture@example.invalid"],
                 ["add", "--", "continuity.py", *[p["file"] for p in manifest["pins"]]],
                 ["commit", "--quiet", "-m", "isolated blind gate baseline"]):
        result = subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    sc = _load_self_checkpoint()
    snap = tmp_path / ".self_mod_snapshot.json"
    sc.SNAP_FILE = snap
    sc._compile_all = lambda: (True, [])
    sc._run_eval = lambda: {"score": 0.0, "passed": 0, "total": 0}
    sc._git_available = lambda: False
    calls = []
    sc._git = lambda *a: calls.append(a) or (0, "")
    rc = sc.cmd_pre("d", "continuity.py")
    assert rc == 1
    assert calls == [], "no git checkpoint may be taken behind a blind gate"
    assert not snap.exists(), "no snapshot may open behind a blind gate"


def test_post_with_real_scores_still_judges(tmp_path):
    # Regression guard for the guard: a REAL eval still flows to the verdict.
    sc = _load_self_checkpoint()
    snap = tmp_path / ".self_mod_snapshot.json"
    source = sc._capture_source("continuity.py", False)
    (tmp_path / "continuity.py").write_text("def fixture_value():\n    return 2\n")
    source["owned_sha256"] = sc._bytes_sha((tmp_path / "continuity.py").read_bytes())
    snap.write_text(json.dumps({
        "description": "d", "target_file": "continuity.py",
        "pre_score": 1.0, "pre_commit": "abc", "use_git": False,
        "timestamp": "2026-07-12T13:56:56", "source_snapshot": source}), encoding="utf-8")
    sc.SNAP_FILE = snap
    sc._compile_all = lambda: (True, [])
    sc._run_eval = lambda: {"score": 0.5, "passed": 100, "total": 200}
    # Not hers to write: the real _capability_score runs the capability battery and
    # overwrites tools/capability_score.json, and the real _rate_close appends an arc
    # (this snapshot is dated 2026-07-12, so its 'duration' was 7.18e6 s) to
    # tools/rate_metrics.jsonl. 770 such rows were in her file on 2026-10-03.
    sc._capability_score = lambda *a, **k: None
    sc._rate_close = lambda *a, **k: None
    rolled = []
    sc._rollback_to = lambda ref, use_git=True: rolled.append(ref) or True
    rc = sc.cmd_post()
    assert rc == 1, "a real regression must still roll back"
    assert rolled == ["abc"]


@pytest.mark.parametrize("marker", ["ASTRA_IN_FAST_EVAL", "ASTRA_IN_SELF_EVAL"])
@pytest.mark.parametrize("action", [["--pre", "nested"], ["--post"], ["--rollback"]])
def test_nested_checkpoint_cli_preserves_outer_session(tmp_path, marker, action):
    """Run the actual CLI with an outer snapshot: no state/Git work is allowed."""
    import subprocess

    tools = tmp_path / "tools"
    tools.mkdir(exist_ok=True)
    for rel, content in {
        "tools/.self_mod_snapshot.json": b'{"outer": "must survive unchanged"}',
        "tools/self_mod_history.json": b'[{"real": "history"}]',
        "tools/self_improve_queue.json": b'[{"real": "task"}]',
        "source.py": b"x = 1\n",
    }.items():
        (tmp_path / rel).write_bytes(content)
    before = {p.relative_to(tmp_path).as_posix(): p.read_bytes()
              for p in tmp_path.rglob("*") if p.is_file()}
    env = dict(os.environ)
    env.pop("ASTRA_IN_FAST_EVAL", None)
    env.pop("ASTRA_IN_SELF_EVAL", None)
    env[marker] = "1"
    env["PYTEST_CURRENT_TEST"] = "nested-fixture (call)"
    result = subprocess.run(
        [sys.executable, str(Path(HERE) / "tools/self_checkpoint.py"), *action],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 3, result.stdout + result.stderr
    assert "UNKNOWN" in result.stdout
    assert "Caller: nested-fixture" in result.stdout
    after = {p.relative_to(tmp_path).as_posix(): p.read_bytes()
             for p in tmp_path.rglob("*") if p.is_file()}
    assert after == before, "an evaluator child must not touch its enclosing arc"
    assert not (tmp_path / ".git").exists()


@pytest.mark.parametrize("marker", ["ASTRA_IN_FAST_EVAL", "ASTRA_IN_SELF_EVAL"])
def test_nested_run_eval_is_unavailable_without_spawning(monkeypatch, marker):
    sc = _load_self_checkpoint()
    monkeypatch.setenv(marker, "1")
    def forbidden(*args, **kwargs):
        pytest.fail("nested grader must not launch another evaluation")
    monkeypatch.setattr(sc.subprocess, "run", forbidden)
    result = sc._run_eval()
    assert sc._eval_unavailable(result)
    assert "UNKNOWN" in result["error"]


def test_fast_human_and_informational_children_inherit_context(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from tools import self_eval

    monkeypatch.setattr(self_eval, "SUITE", {"human": ["human.py"], "owned": ["owned.py"]})
    monkeypatch.setattr(self_eval, "HUMAN_FAST_GROUPS", ["human"])
    monkeypatch.setattr(self_eval, "ASTRA_OWNED_GROUPS", ["owned"])
    monkeypatch.setattr(self_eval, "_load_astra_extensions", lambda: {})
    monkeypatch.setattr(self_eval, "_resolve_test_paths", lambda files: (files, []))
    monkeypatch.setattr(self_eval, "_capability_overlay", lambda: None)
    monkeypatch.setenv("ASTRA_IN_SELF_EVAL", "1")
    calls = []
    def fake_runner(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout="2 passed in 0.01s", stderr="")
    monkeypatch.setattr(self_eval.subprocess, "run", fake_runner)
    result = self_eval.evaluate_fast(tmp_path)
    assert len(calls) == 2
    assert result["total"] == 2, "informational tests must not enter graded totals"
    assert result["astra_total"] == 2
    for _, kwargs in calls:
        assert kwargs["env"]["ASTRA_IN_FAST_EVAL"] == "1"
        assert kwargs["env"]["ASTRA_IN_SELF_EVAL"] == "1"


@pytest.mark.parametrize("marker", ["ASTRA_IN_FAST_EVAL", "ASTRA_IN_SELF_EVAL"])
def test_evaluator_cannot_advance_apprentice_state(monkeypatch, tmp_path, marker):
    import dream_exec
    from dream_exec import ChainExecutorMixin

    tools = tmp_path / "tools"
    tools.mkdir(exist_ok=True)
    snapshot = tools / ".self_mod_snapshot.json"
    snapshot.write_text(json.dumps({
        "task_id": "outer", "banner_ignored": 99, "author": "human",
        "target_file": "source.py", "task_old_text": "x = 1",
        "task_instruction": "Replace it with exactly this line: x = 2",
    }), encoding="utf-8")
    (tmp_path / "source.py").write_text("x = 2\n", encoding="utf-8")
    original = snapshot.read_bytes()
    executor = ChainExecutorMixin.__new__(ChainExecutorMixin)
    executor._root = str(tmp_path)
    def forbidden(*args, **kwargs):
        pytest.fail("an evaluator must not even reconcile or tick the outer apprentice arc")
    executor._si_reconcile_inflight = forbidden
    executor._atomic_write_text = forbidden
    executor._execute_architect_command = forbidden
    monkeypatch.setattr(dream_exec, "open", forbidden, raising=False)
    monkeypatch.setenv(marker, "1")
    assert executor._maybe_autocomplete_apprentice("PATCH: source.py | x | y") is None
    assert snapshot.read_bytes() == original
    assert sorted(p.name for p in tools.iterdir()) == [snapshot.name]


def test_status_reports_unknown_for_unavailable_eval(monkeypatch, capsys):
    sc = _load_self_checkpoint()
    monkeypatch.setattr(sc, "_run_eval", lambda: {"score": 0, "total": 0, "error": "nested"})
    assert sc.cmd_status() == 3
    output = capsys.readouterr().out
    assert "UNKNOWN" in output
    assert "Score:" not in output


@pytest.mark.parametrize("marker", ["ASTRA_IN_FAST_EVAL", "ASTRA_IN_SELF_EVAL"])
def test_nested_executor_self_improve_refuses_before_snapshot_reconcile(monkeypatch, tmp_path, marker):
    from dream_exec import ChainExecutorMixin
    executor = ChainExecutorMixin.__new__(ChainExecutorMixin)
    executor._root = str(tmp_path)
    def forbidden(*args, **kwargs):
        pytest.fail("nested SELF_IMPROVE must not read or alter the outer snapshot")
    executor._si_reconcile_inflight = forbidden
    executor._atomic_write_text = forbidden
    monkeypatch.setenv(marker, "1")
    for action in ("--post", "--rollback", "--status", "continuity.py | nested"):
        result = executor._execute_architect_command("SELF_IMPROVE: " + action)
        assert result.startswith("BLOCKED_EVAL_UNAVAILABLE"), result


def test_failed_auto_abandon_retains_snapshot_and_queue(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import dream_exec
    tools = tmp_path / "tools"
    (tools / "self_checkpoint.py").write_text("# fixture compiler must never execute\n")
    snapshot = tools / ".self_mod_snapshot.json"
    queue = tools / "self_improve_queue.json"
    snap = {"description": "real fixture", "target_file": "continuity.py", "task_id": "one"}
    snapshot.write_text(json.dumps(snap))
    queue.write_text('[{"id":"one","status":"pending"}]')
    before = (snapshot.read_bytes(), queue.read_bytes())
    executor = dream_exec.ChainExecutorMixin.__new__(dream_exec.ChainExecutorMixin)
    executor._root = str(tmp_path)
    monkeypatch.setattr(dream_exec, "_run_checkpoint", lambda *args:
                        SimpleNamespace(returncode=3, stdout="UNKNOWN ownership", stderr=""))
    result = executor._si_auto_abandon_stuck(snap, "fixture refusal")
    assert result.startswith("BLOCKED_EVAL_UNAVAILABLE")
    assert (snapshot.read_bytes(), queue.read_bytes()) == before


@pytest.mark.parametrize("code,label", [(4, "BLOCKED_NOOP"), (5, "BLOCKED_DUPLICATE"), (9, "BLOCKED_CONTRACT")])
def test_held_post_receipt_is_not_reported_as_rollback(monkeypatch, tmp_path, code, label):
    from types import SimpleNamespace
    import dream_exec
    from unittest.mock import MagicMock
    monkeypatch.delenv("ASTRA_IN_FAST_EVAL", raising=False)
    monkeypatch.delenv("ASTRA_IN_SELF_EVAL", raising=False)
    (tmp_path / "tools/self_checkpoint.py").write_text("# isolated fixture\n")
    executor = dream_exec.ChainExecutorMixin.__new__(dream_exec.ChainExecutorMixin)
    executor._root = str(tmp_path)
    executor.brain = MagicMock()
    executor._si_reconcile_inflight = lambda: ({"target_file": "continuity.py"}, "")
    executor._si_note_zero_byte_fail = MagicMock()
    monkeypatch.setattr(dream_exec, "_run_checkpoint", lambda *args:
                        SimpleNamespace(returncode=code, stdout="held fixture", stderr=""))
    result = executor._execute_architect_command("SELF_IMPROVE: --post")
    assert result.startswith(label), result
    assert "ROLLED_BACK" not in result
    executor._si_note_zero_byte_fail.assert_not_called()
