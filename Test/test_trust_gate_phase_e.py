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


def _load_self_checkpoint():
    p = os.path.join(HERE, "tools", "self_checkpoint.py")
    spec = importlib.util.spec_from_file_location("self_checkpoint_under_test", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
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
    snap.write_text(json.dumps({
        "description": "d", "target_file": "continuity.py",
        "pre_score": 0.0, "pre_commit": "abc", "use_git": True,
        "timestamp": "2026-07-12T13:56:56"}), encoding="utf-8")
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
    sc = _load_self_checkpoint()
    snap = tmp_path / ".self_mod_snapshot.json"
    sc.SNAP_FILE = snap
    sc._compile_all = lambda: (True, [])
    sc._run_eval = lambda: {"score": 0.0, "passed": 0, "total": 0}
    sc._git_available = lambda: True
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
    snap.write_text(json.dumps({
        "description": "d", "target_file": "continuity.py",
        "pre_score": 1.0, "pre_commit": "abc", "use_git": False,
        "timestamp": "2026-07-12T13:56:56"}), encoding="utf-8")
    sc.SNAP_FILE = snap
    sc._compile_all = lambda: (True, [])
    sc._run_eval = lambda: {"score": 0.5, "passed": 100, "total": 200}
    rolled = []
    sc._rollback_to = lambda ref, use_git=True: rolled.append(ref)
    rc = sc.cmd_post()
    assert rc == 1, "a real regression must still roll back"
    assert rolled == ["abc"]
