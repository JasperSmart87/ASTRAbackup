"""Real Git fixture repos and source leases; never operate on the main checkout.

Injected measurements exercise checkpoint policy, not actual capability gains.
The temporary repo deliberately tracks dirty personal-state stand-ins and has
an unrelated staged source edit, matching the dangerous original condition.
"""
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

@pytest.fixture(autouse=True)
def _fix175_gate_off(monkeypatch):
    """fix175: this file tests the legacy write path itself; the self-edit gate (ASTRA_SELF_EDIT_GATE,
    default on) holds these writes for Jasper and is covered by tests/test_fix175.py."""
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE", "0")


MAIN = Path(__file__).resolve().parents[1]


def git(root, *args):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True,
                            text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


@pytest.fixture
def campaign(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("isolated_checkpoint", MAIN / "tools/self_checkpoint.py")
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tools").mkdir()
    target = tmp_path / "continuity.py"
    target.write_text("def value():\n    return 1\n", encoding="utf-8")
    (tmp_path / "other.py").write_text("other = 1\n")
    (tmp_path / "state.json").write_bytes(b'{"real": "fixture baseline"}')
    (tmp_path / "lived.sqlite3").write_bytes(b"fixture database baseline")
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "config", "user.name", "Checkpoint fixture")
    git(tmp_path, "config", "user.email", "fixture@example.invalid")
    git(tmp_path, "config", "core.autocrlf", "false")
    git(tmp_path, "add", "--", "continuity.py", "other.py", "state.json", "lived.sqlite3")
    git(tmp_path, "commit", "--quiet", "-m", "fixture baseline")
    (tmp_path / "state.json").write_bytes(b'{"real": "fixture live changed"}')
    (tmp_path / "lived.sqlite3").write_bytes(b"fixture database LIVE bytes")
    (tmp_path / "other.py").write_text("other = 7\n")
    git(tmp_path, "add", "--", "other.py")
    target.write_text("def value():\n    return 2\n")
    sc.PROJECT = tmp_path
    sc.SNAP_FILE = tmp_path / "tools/.self_mod_snapshot.json"
    sc.HISTORY_FILE = tmp_path / "tools/self_mod_history.json"
    sc.EVAL_TOOL = tmp_path / "tools/self_eval.py"
    sc.__file__ = str(tmp_path / "tools/self_checkpoint.py")
    sc._run_eval = lambda: {"score": 1.0, "graded_score": 1.0, "passed": 2, "total": 2}
    sc._capability_score = lambda **kwargs: None
    sc._record_edit_ledger = lambda **kwargs: None
    sc._rate_close = lambda *args, **kwargs: None
    sc._check_trust_expansion = lambda: None
    import repo_health, immutable_check, autonomy_price, rate_metrics
    monkeypatch.setattr(repo_health, "refuse_pre_if_locked", lambda root: (True, "fixture clear"))
    monkeypatch.setattr(immutable_check, "refuse_pre_if_immutable_broken", lambda root: (True, "fixture pins"))
    monkeypatch.setattr(autonomy_price, "price", lambda target: {"require_contract": False})
    monkeypatch.setattr(rate_metrics, "record_arc_open", lambda **kwargs: None)
    monkeypatch.setenv("ASTRA_USE_GIT", "1")
    monkeypatch.setenv("ASTRA_TRANSFER_CHECK", "0")
    monkeypatch.delenv("ASTRA_REQUIRE_CONTRACT", raising=False)
    monkeypatch.delenv("ASTRA_CONTRACT_PATH", raising=False)
    # Use the actual compile subprocess sweep, constrained to this fixture root.
    sc.PYTHON = __import__("sys").executable
    sc.fixture_root = tmp_path
    sc.fixture_target = target
    sc.fixture_before = target.read_bytes()
    sc.fixture_preserved = {name: (tmp_path / name).read_bytes()
                           for name in ("state.json", "lived.sqlite3", "other.py")}
    sc.fixture_index = git(tmp_path, "rev-parse", ":other.py")
    return sc


def assert_preserved(sc):
    for name, data in sc.fixture_preserved.items():
        assert (sc.fixture_root / name).read_bytes() == data
    assert git(sc.fixture_root, "rev-parse", ":other.py") == sc.fixture_index
    assert git(sc.fixture_root, "diff", "--cached", "--name-only") == "other.py"
    assert git(sc.fixture_root, "show", "HEAD:state.json") == '{"real": "fixture baseline"}'
    assert git(sc.fixture_root, "show", "HEAD:lived.sqlite3") == "fixture database baseline"


def open_and_patch(sc):
    assert sc.cmd_pre("fixture measured target", "continuity.py") == 0
    assert_preserved(sc)
    sc.apply_source_patch(sc.fixture_root, "continuity.py", "def value():\n    return 3\n",
                          sc._bytes_sha(sc.fixture_target.read_bytes()))


def test_pre_and_post_commit_only_elected_source_preserve_dirty_records_and_index(campaign):
    sc = campaign
    open_and_patch(sc)
    assert git(sc.fixture_root, "show", "--format=", "--name-only", "HEAD") == "continuity.py"
    assert sc.cmd_post() == 0
    assert not sc.SNAP_FILE.exists()
    assert git(sc.fixture_root, "show", "--format=", "--name-only", "HEAD") == "continuity.py"
    assert "return 3" in git(sc.fixture_root, "show", "HEAD:continuity.py")
    assert_preserved(sc)


def test_rollback_restores_exact_preimage_only_without_git_reset(campaign):
    sc = campaign
    open_and_patch(sc)
    pre_head = git(sc.fixture_root, "rev-parse", "HEAD")
    assert sc.cmd_rollback() == 0
    assert sc.fixture_target.read_bytes() == sc.fixture_before
    assert git(sc.fixture_root, "rev-parse", "HEAD") == pre_head
    assert not sc.SNAP_FILE.exists()
    assert_preserved(sc)


@pytest.mark.parametrize("measurement", [
    {"score": 1.0, "total": 2, "incomplete": True},
    {"score": 1.0, "total": 2, "unmeasured": ["group"]},
    {"score": 1.0, "total": 2, "timed_out": True},
    {"score": float("nan"), "total": 2},
    {"score": float("inf"), "total": 2},
    {"score": 0.0, "total": 0},
])
def test_incomplete_or_nonfinite_post_is_unknown_without_commit_or_restore(campaign, measurement):
    sc = campaign
    open_and_patch(sc)
    before_source, before_head = sc.fixture_target.read_bytes(), git(sc.fixture_root, "rev-parse", "HEAD")
    sc._run_eval = lambda: measurement
    assert sc.cmd_post() == 3
    assert sc.SNAP_FILE.exists()
    assert sc.fixture_target.read_bytes() == before_source
    assert git(sc.fixture_root, "rev-parse", "HEAD") == before_head
    assert not sc.HISTORY_FILE.exists()
    assert_preserved(sc)


@pytest.mark.parametrize("method", ["cmd_post", "cmd_rollback"])
def test_intervening_source_edit_preserved_and_session_held(campaign, method):
    sc = campaign
    open_and_patch(sc)
    sc.fixture_target.write_bytes(b"# human intervening source\nhuman = 100\n")
    before = sc.fixture_target.read_bytes()
    assert getattr(sc, method)() == 3
    assert sc.fixture_target.read_bytes() == before
    assert sc.SNAP_FILE.exists()
    assert_preserved(sc)


def test_intervening_staged_target_refuses_rollback_and_preserves_index(campaign):
    sc = campaign
    open_and_patch(sc)
    git(sc.fixture_root, "add", "--", "continuity.py")
    before_index = git(sc.fixture_root, "rev-parse", ":continuity.py")
    before_source = sc.fixture_target.read_bytes()
    assert sc.cmd_rollback() == 3
    assert git(sc.fixture_root, "rev-parse", ":continuity.py") == before_index
    assert sc.fixture_target.read_bytes() == before_source
    assert sc.SNAP_FILE.exists()


def test_legacy_snapshot_is_never_restored_or_silently_replaced(campaign):
    sc = campaign
    legacy = {"description": "live legacy", "target_file": "continuity.py",
              "pre_score": 0.5, "pre_commit": "old", "use_git": True}
    sc.SNAP_FILE.write_text(json.dumps(legacy))
    original = sc.SNAP_FILE.read_bytes()
    assert sc.cmd_pre("new", "continuity.py") == 3
    assert sc.cmd_post() == 3
    assert sc.cmd_rollback() == 3
    assert sc.SNAP_FILE.read_bytes() == original
    assert sc.fixture_target.read_bytes() == sc.fixture_before
    assert_preserved(sc)


@pytest.mark.parametrize("target", ["state.json", "lived.sqlite3", "../outside.py", "/outside.py", "tools/../../outside.py", "untracked.py"])
def test_scope_never_tracks_private_or_unreviewed_targets(campaign, target):
    sc = campaign
    (sc.fixture_root / "untracked.py").write_text("new = 1\n")
    head = git(sc.fixture_root, "rev-parse", "HEAD")
    assert sc.cmd_pre("scope fixture", target) == 3
    assert not sc.SNAP_FILE.exists()
    assert git(sc.fixture_root, "rev-parse", "HEAD") == head
    assert_preserved(sc)


def test_pre_measurement_intervening_edit_cannot_be_captured_as_original(campaign):
    sc = campaign
    def evaluate():
        sc.fixture_target.write_text("intervening = 100\n")
        return {"score": 1.0, "total": 2}
    sc._run_eval = evaluate
    head = git(sc.fixture_root, "rev-parse", "HEAD")
    assert sc.cmd_pre("race", "continuity.py") == 3
    assert not sc.SNAP_FILE.exists()
    assert sc.fixture_target.read_text() == "intervening = 100\n"
    assert git(sc.fixture_root, "rev-parse", "HEAD") == head
    assert_preserved(sc)


def test_post_measurement_intervening_edit_cannot_be_committed(campaign):
    sc = campaign
    open_and_patch(sc)
    head = git(sc.fixture_root, "rev-parse", "HEAD")
    def evaluate():
        sc.fixture_target.write_text("intervening = 100\n")
        return {"score": 1.0, "total": 2}
    sc._run_eval = evaluate
    assert sc.cmd_post() == 3
    assert sc.SNAP_FILE.exists()
    assert sc.fixture_target.read_text() == "intervening = 100\n"
    assert git(sc.fixture_root, "rev-parse", "HEAD") == head
    assert not sc.HISTORY_FILE.exists()
    assert_preserved(sc)


def test_crash_between_source_journal_and_write_preserves_recoverable_lease(campaign, monkeypatch):
    sc = campaign
    assert sc.cmd_pre("write fixture", "continuity.py") == 0
    write = sc._write_source_bytes
    monkeypatch.setattr(sc, "_write_source_bytes", lambda *args: (_ for _ in ()).throw(OSError("fixture interruption")))
    with pytest.raises(OSError):
        sc.apply_source_patch(sc.fixture_root, "continuity.py", "value = 7\n", sc._bytes_sha(sc.fixture_target.read_bytes()))
    assert json.loads(sc.SNAP_FILE.read_text())["source_snapshot"]["write_pending"]
    assert sc.fixture_target.read_bytes() == sc.fixture_before
    monkeypatch.setattr(sc, "_write_source_bytes", write)
    assert sc.cmd_rollback() == 0
    assert_preserved(sc)


def test_wrong_patch_target_and_stale_read_are_refused_before_write(campaign):
    sc = campaign
    assert sc.cmd_pre("patch fixture", "continuity.py") == 0
    before_source, before_snapshot = sc.fixture_target.read_bytes(), sc.SNAP_FILE.read_bytes()
    with pytest.raises(ValueError, match="differs"):
        sc.apply_source_patch(sc.fixture_root, "other.py", "other = 3\n", "stale")
    with pytest.raises(ValueError, match="after PATCH read"):
        sc.apply_source_patch(sc.fixture_root, "continuity.py", "value = 9\n", "stale")
    assert sc.fixture_target.read_bytes() == before_source
    assert sc.SNAP_FILE.read_bytes() == before_snapshot
    assert_preserved(sc)
