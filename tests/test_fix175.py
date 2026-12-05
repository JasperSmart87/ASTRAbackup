"""fix175 self-edit gate: every source write waits for Jasper; side doors closed.
Runs on temp roots only (never the live tree). Learning hooks are captured, not written."""
import base64
import hashlib
import importlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

MAIN = Path(__file__).resolve().parents[1]
if str(MAIN) not in sys.path:
    sys.path.insert(0, str(MAIN))


def _sha(b):
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE_KEY_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE_DIR", str(tmp_path / "gate"))
    monkeypatch.setenv("ASTRA_EDIT_LEDGER_PATH", str(tmp_path / "ledger.jsonl"))
    monkeypatch.setenv("ASTRA_LIFECYCLE_DIR", str(tmp_path / "lc"))
    monkeypatch.setenv("ASTRA_BOUNDARY_GRADER_PINNED", "0")
    monkeypatch.setenv("ASTRA_SELF_EDIT_LIFECYCLE", "0")
    monkeypatch.setenv("ASTRA_SELF_MODEL", "0")
    monkeypatch.delenv("ASTRA_SELF_EDIT_GATE", raising=False)
    for k in ("ASTRA_LIFECYCLE_PROTECT_BOOT", "ASTRA_LIFECYCLE_CHECKED_BOOT", "ASTRA_LIFECYCLE_JASPER_REVIEW",
              "ASTRA_SELF_EDIT_OPEN", "ASTRA_ALLOWLIST_ADVISORY"):
        monkeypatch.delenv(k, raising=False)
    import self_edit_gate as g
    importlib.reload(g)
    learned = []
    real_learn = g._learn

    def _learn(e, status, success, summary):
        learned.append((status, success, e.get("target"), summary))
        # keep the edit-ledger row (temp path) but not the timeline / self-model writes
        import edit_ledger  # noqa: F401
    monkeypatch.setattr(g, "_learn", _learn)
    root = tmp_path / "root"
    (root / "tools").mkdir(parents=True)
    (root / "continuity.py").write_bytes(b"def value():\n    return 1\n")
    return SimpleNamespace(g=g, root=root, learned=learned, tmp=tmp_path, real_learn=real_learn)


def _checkpoint(monkeypatch, root):
    spec = importlib.util.spec_from_file_location("cp_fix175", MAIN / "tools" / "self_checkpoint.py")
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)
    monkeypatch.chdir(root)
    monkeypatch.setattr(sc, "PROJECT", Path(root))
    data = (root / "continuity.py").read_bytes()
    snap = {"target_file": "continuity.py", "description": "make value return 2; predict: none - test",
            "source_snapshot": {"version": 1, "target": "continuity.py", "before_sha256": _sha(data),
                                "before_base64": base64.b64encode(data).decode(), "owned_sha256": _sha(data)}}
    (root / "tools" / ".self_mod_snapshot.json").write_text(json.dumps(snap), encoding="utf-8")
    return sc, data


NEW = "def value():\n    return 2\n"


def test_unapproved_patch_is_held_queued_and_not_written(env, monkeypatch):
    sc, before = _checkpoint(monkeypatch, env.root)
    with pytest.raises(ValueError) as ei:
        sc.apply_source_patch(env.root, "continuity.py", NEW, _sha(before))
    assert type(ei.value).__name__ == "Held"
    msg = str(ei.value)
    assert msg.startswith("PENDING:") and "waiting for Jasper" in msg and "Nothing was written" in msg
    assert (env.root / "continuity.py").read_bytes() == before
    [e] = env.g.pending(str(env.root))
    assert e["target"] == "continuity.py" and "return 2" in e["diff"] and "make value return 2" in e["reason"]
    assert e["base_sha"] == _sha(before)
    assert env.learned[-1][:2] == ("pending_jasper", None)


def test_lifecycle_switch_does_not_matter(env, monkeypatch):
    for v in ("0", "1"):
        monkeypatch.setenv("ASTRA_SELF_EDIT_LIFECYCLE", v)
        monkeypatch.setenv("ASTRA_LIFECYCLE_JASPER_REVIEW", "0")
        sc, before = _checkpoint(monkeypatch, env.root)
        monkeypatch.setattr(sc, "_lifecycle", lambda: SimpleNamespace(
            gate_patch=lambda *a, **k: (True, "ok"), note_applied=lambda *a, **k: None))
        with pytest.raises(ValueError):
            sc.apply_source_patch(env.root, "continuity.py", NEW, _sha(before))
        assert (env.root / "continuity.py").read_bytes() == before


def test_open_and_advisory_switches_do_not_lift_the_gate(env, monkeypatch):
    monkeypatch.setenv("ASTRA_SELF_EDIT_OPEN", "1")
    monkeypatch.setenv("ASTRA_ALLOWLIST_ADVISORY", "1")
    sc, before = _checkpoint(monkeypatch, env.root)
    with pytest.raises(ValueError):
        sc.apply_source_patch(env.root, "continuity.py", NEW, _sha(before))
    assert (env.root / "continuity.py").read_bytes() == before


def test_jasper_approval_applies_inside_her_session_and_marks_applied(env, monkeypatch):
    sc, before = _checkpoint(monkeypatch, env.root)
    with pytest.raises(ValueError):
        sc.apply_source_patch(env.root, "continuity.py", NEW, _sha(before))
    key = env.g.pending(str(env.root))[0]["key"]
    sys.modules["tools.self_checkpoint"] = sc   # the applier uses her session's writer
    try:
        e = env.g.approve(str(env.root), key, "dashboard", "fine")
    finally:
        sys.modules.pop("tools.self_checkpoint", None)
    assert e["status"] == "applied", e
    assert (env.root / "continuity.py").read_text() == NEW
    snap = json.loads((env.root / "tools" / ".self_mod_snapshot.json").read_text())
    assert snap["source_snapshot"]["owned_sha256"] == _sha(NEW.encode())   # her --post evaluates it
    assert any(s == "approved_by_jasper_applied" and ok for s, ok, *_ in env.learned)


def test_approval_without_session_writes_atomically(env):
    root = str(env.root)
    before = (env.root / "continuity.py").read_bytes()
    with pytest.raises(env.g.Held):
        env.g.check_write(root, "continuity.py", NEW, old_text=before.decode(), base_sha=_sha(before),
                          reason="r", via="test")
    key = env.g.pending(root)[0]["key"]
    e = env.g.approve(root, key, "terminal")
    assert e["status"] == "applied" and (env.root / "continuity.py").read_text() == NEW


def test_stale_approval_is_not_written(env):
    root = str(env.root)
    before = (env.root / "continuity.py").read_bytes()
    with pytest.raises(env.g.Held):
        env.g.check_write(root, "continuity.py", NEW, old_text=before.decode(), base_sha=_sha(before), via="t")
    (env.root / "continuity.py").write_bytes(b"x = 3\n")
    e = env.g.approve(root, env.g.pending(root)[0]["key"], "dashboard")
    assert e["status"] == "stale" and (env.root / "continuity.py").read_text() == "x = 3\n"
    assert any(s == "approved_but_stale" and ok is False for s, ok, *_ in env.learned)


def test_denied_is_an_honest_outcome_and_not_requeued(env):
    root = str(env.root)
    before = (env.root / "continuity.py").read_bytes()
    with pytest.raises(env.g.Held):
        env.g.check_write(root, "continuity.py", NEW, old_text=before.decode(), base_sha=_sha(before), via="t")
    key = env.g.pending(root)[0]["key"]
    with pytest.raises(ValueError):
        env.g.deny(root, key, "dashboard", "")          # she asked for a reason every time
    env.g.deny(root, key, "dashboard", "not now")
    assert any(s == "denied_by_jasper" and ok is False for s, ok, *_ in env.learned)
    with pytest.raises(env.g.Held) as h:
        env.g.check_write(root, "continuity.py", NEW, old_text=before.decode(), base_sha=_sha(before), via="t")
    assert str(h.value).startswith("DENIED:") and "not now" in str(h.value)
    assert (env.root / "continuity.py").read_bytes() == before
    line = env.g.context_line(root)
    assert "turned down: continuity.py" in line and "waits for Jasper's approval" in line


def test_forged_approval_without_signature_does_not_pass(env):
    root = str(env.root)
    before = (env.root / "continuity.py").read_bytes()
    with pytest.raises(env.g.Held):
        env.g.check_write(root, "continuity.py", NEW, old_text=before.decode(), base_sha=_sha(before), via="t")
    key = env.g.pending(root)[0]["key"]
    p = Path(env.g._entry_path(key, root))
    e = json.loads(p.read_text())
    e["status"] = "approved"
    e["decision"] = {"decision": "approved", "by": "dashboard", "at": 1.0, "sig": "0" * 64}
    p.write_text(json.dumps(e))
    with pytest.raises(env.g.Held):
        env.g.check_write(root, "continuity.py", NEW, old_text=before.decode(), base_sha=_sha(before), via="t")


def test_gate_files_never_proposed(env):
    for f in ("self_edit_gate.py", "tools/self_checkpoint.py", "tools/kill_switch.py"):
        with pytest.raises(env.g.Held) as h:
            env.g.check_write(str(env.root), f, "x=1\n", old_text="", base_sha="", via="t")
        assert h.value.status == "refused"
    assert env.g.pending(str(env.root)) == []


def test_workspace_tools_and_data_are_not_source(env):
    for f in ("astra_workspace/paper/a.py", "astra_tools/t.py", "data/x.json", "logs/a.txt"):
        assert env.g.check_write(str(env.root), f, "x", old_text="", base_sha="", via="t") is None


def test_gate_off_restores_old_behaviour(env, monkeypatch):
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE", "0")
    sc, before = _checkpoint(monkeypatch, env.root)
    sc.apply_source_patch(env.root, "continuity.py", NEW, _sha(before))
    assert (env.root / "continuity.py").read_text() == NEW


def test_gate_unloadable_fails_closed(env, monkeypatch):
    sc, before = _checkpoint(monkeypatch, env.root)
    monkeypatch.setattr(sc, "_gate_module", lambda root: (_ for _ in ()).throw(ImportError("gone")))
    with pytest.raises(ValueError) as ei:
        sc.apply_source_patch(env.root, "continuity.py", NEW, _sha(before))
    assert "fail closed" in str(ei.value)
    assert (env.root / "continuity.py").read_bytes() == before


def _multi_shadow(monkeypatch, root):
    spec = importlib.util.spec_from_file_location("ms_fix175", MAIN / "tools" / "multi_shadow.py")
    ms = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ms)
    monkeypatch.setattr(ms, "PROJECT", Path(root))
    monkeypatch.setattr(ms, "REPORT_FILE", Path(root) / "tools" / "ms_report.json")
    monkeypatch.setattr(ms, "_run_eval", lambda: (_ for _ in ()).throw(AssertionError("race must not run")))
    return ms


def test_shadow_merge_never_trial_writes_and_queues_candidates(env, monkeypatch):
    ms = _multi_shadow(monkeypatch, env.root)
    cdir = env.tmp / "cands"
    cdir.mkdir()
    for i in (2, 3):
        (cdir / f"c{i}.json").write_text(json.dumps({"target_file": "continuity.py", "old_text": "return 1",
                                                     "new_text": f"return {i}", "description": f"cand {i}"}))
    before = (env.root / "continuity.py").read_bytes()
    rep = ms.race(str(cdir))
    assert rep["status"] == "held" and rep["promoted"] is False and len(rep["held"]) == 2
    assert (env.root / "continuity.py").read_bytes() == before
    assert len(env.g.pending(str(env.root))) == 2
    err = ms._apply_patch("continuity.py", "return 1", "return 9", "promote")
    assert err.startswith("held:") and (env.root / "continuity.py").read_bytes() == before


def test_whitelist_growth_needs_jasper(env, monkeypatch):
    root = str(env.root)
    aw = env.root / "tools" / "approved_whitelist.json"
    aw.write_text(json.dumps([{"file": "config.py", "approved_at": "2026-08-13T08:51:04"}]))
    (env.root / "tools" / "self_mod_history.json").write_text(json.dumps([{"delta": 0.5}] * 3))   # trust level 1
    b = env.g.ensure_baseline(root)
    assert b["files"] == ["config.py"] and b["trust_level"] == 1
    # her own (unsigned) addition does not count; a baseline entry does; Jasper's signed one does
    mine = {"file": "brain.py", "approved_at": "2026-11-30T03:00:00"}
    assert not env.g.whitelist_entry_counts(root, mine, b)
    assert env.g.whitelist_entry_counts(root, {"file": "config.py"}, b)
    jas = env.g.sign_whitelist_entry({"file": "vessel.py", "approved_at": "2026-11-30T03:01:00"})
    assert env.g.whitelist_entry_counts(root, jas, b)
    # tampered baseline is not trusted
    bp = Path(env.g._baseline_path(root))
    t = json.loads(bp.read_text()); t["files"].append("brain.py"); bp.write_text(json.dumps(t))
    assert env.g.baseline(root).get("missing")
    # a whitelist proposal, approved by Jasper, lands signed
    msg = env.g.propose_whitelist(root, "outcome.py", "trust growth", "test")
    assert msg.startswith("PENDING:")
    key = [e for e in env.g.pending(root) if e["kind"] == "whitelist"][0]["key"]
    env.g.approve(root, key, "dashboard")
    ent = [x for x in json.loads(aw.read_text()) if x["file"] == "outcome.py"][0]
    assert env.g.whitelist_entry_counts(root, ent, env.g.baseline(root, ["config.py"], 1))


def test_dream_exec_whitelist_and_writers(env, monkeypatch):
    import dream_exec as de
    probe = de.ChainExecutorMixin.__new__(de.ChainExecutorMixin)
    probe._root = str(env.root)
    monkeypatch.setenv("ASTRA_SELF_EDIT_OPEN", "0")
    monkeypatch.setattr(de.ChainExecutorMixin, "_si_is_denied", lambda self, p: False)
    aw = env.root / "tools" / "approved_whitelist.json"
    aw.write_text(json.dumps([{"file": "config.py", "approved_at": "a"}]))
    (env.root / "tools" / "self_mod_history.json").write_text(json.dumps([]))
    wl = probe._si_effective_whitelist()
    assert "config.py" in wl and "coping.py" not in wl        # baseline frozen at trust 0
    data = json.loads(aw.read_text()); data.append({"file": "brain.py", "approved_at": "b"}); aw.write_text(json.dumps(data))
    (env.root / "tools" / "self_mod_history.json").write_text(json.dumps([{"delta": 0.5}] * 6))   # trust 2 now
    wl = probe._si_effective_whitelist()
    assert "brain.py" not in wl and "coping.py" not in wl and "outcome.py" not in wl
    kinds = sorted(e["target"] for e in env.g.pending(str(env.root)) if e["kind"] == "whitelist")
    assert kinds == ["coping.py", "outcome.py"]                # trust growth became proposals
    # writers outside apply_source_patch
    out = probe._gate_source_write("continuity.py", NEW, "def value():\n    return 1\n", "PROMOTE_VERB X", "PROMOTE_VERB")
    assert isinstance(out, str) and out.startswith("PENDING:")
    assert (env.root / "continuity.py").read_text() == "def value():\n    return 1\n"
    monkeypatch.setattr(de.ChainExecutorMixin, "_si_is_denied", de.ChainExecutorMixin._si_is_denied)


def test_gate_files_denied_as_targets(env):
    import dream_exec as de
    probe = de.ChainExecutorMixin.__new__(de.ChainExecutorMixin)
    probe._root = str(env.root)
    assert probe._si_is_denied("self_edit_gate.py")


def test_curriculum_auto_add_becomes_proposal(env, monkeypatch):
    spec = importlib.util.spec_from_file_location("cu_fix175", MAIN / "tools" / "curriculum.py")
    cu = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cu)
    awp = env.root / "tools" / "approved_whitelist.json"
    awp.write_text("[]")
    monkeypatch.setattr(cu, "PROJECT", env.root)
    monkeypatch.setattr(cu, "APPROVED_WL", awp)
    monkeypatch.setattr(cu, "_sandbox_target", lambda t: env.root / t)
    cu._ensure_sandbox_whitelisted("tools/curriculum_sandbox/si_rate_tag.py")
    assert json.loads(awp.read_text()) == []
    assert [e["target"] for e in env.g.pending(str(env.root))] == ["tools/curriculum_sandbox/si_rate_tag.py"]


def test_queue_cap_is_honest(env, monkeypatch):
    monkeypatch.setattr(env.g, "MAX_PENDING", 2)
    root = str(env.root)
    for i in range(2):
        with pytest.raises(env.g.Held):
            env.g.check_write(root, "continuity.py", f"x={i}\n", old_text="", base_sha="", via="t")
    with pytest.raises(env.g.Held) as h:
        env.g.check_write(root, "continuity.py", "x=9\n", old_text="", base_sha="", via="t")
    assert h.value.status == "queue_full" and "neither written nor queued" in str(h.value)


def test_real_learning_rows_reach_the_edit_ledger(env, monkeypatch):
    monkeypatch.setattr(env.g, "_learn", env.real_learn)
    import self_judgment
    monkeypatch.setattr(self_judgment, "record_review", lambda *a, **k: None)
    root = str(env.root)
    with pytest.raises(env.g.Held):
        env.g.check_write(root, "continuity.py", NEW, old_text="", base_sha="", reason="why", via="t")
    rows = [json.loads(x) for x in (env.tmp / "ledger.jsonl").read_text().splitlines()]
    assert rows[-1]["status"] == "pending_jasper" and rows[-1]["source"] == "self_edit_gate"
    assert rows[-1]["accepted"] is False


def test_app_endpoint_requires_panel_header_and_loopback():
    src = (MAIN / "app.py").read_text(encoding="utf-8")
    i = src.index('@app.route("/api/self_edit_gate"')
    body = src[i:i + 3500]
    assert 'X-Astra-Jasper-Panel' in body and '127.0.0.1' in body and '"approve"' in body
    html = (MAIN / "templates" / "index.html").read_text(encoding="utf-8")
    assert "'X-Astra-Jasper-Panel':'1'" in html and "/api/self_edit_gate" in html


def test_boot_protected_file_is_never_written_by_the_applier(env, monkeypatch):
    monkeypatch.setenv("ASTRA_LIFECYCLE_PROTECT_BOOT", "1")
    root = str(env.root)
    (env.root / "app.py").write_bytes(b"print(1)\n")
    with pytest.raises(env.g.Held):
        env.g.check_write(root, "app.py", "print(2)\n", old_text="print(1)\n", base_sha=_sha(b"print(1)\n"), via="t")
    e = env.g.approve(root, env.g.pending(root)[0]["key"], "dashboard")
    assert e["status"] == "failed" and (env.root / "app.py").read_bytes() == b"print(1)\n"
