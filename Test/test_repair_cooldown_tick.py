"""ASTRA_REPAIR_COOLDOWN_TICK (2026-10-12): resolve_obligation burns down the
repair-abandon cooldown by cycle, like its SI twin. Before this, nothing ticked
it, so a repair target stayed cooled until the 1800 s time limit."""
import continuity as c


def _ws(tmp_path):
    ws = tmp_path / "astra_workspace"
    ws.mkdir()
    return str(ws)


def _cycles(ws, n):
    for _ in range(n):
        c.resolve_obligation([], workspace=ws, mutate=True)


def test_cooldown_expires_after_its_cycles(tmp_path, monkeypatch):
    monkeypatch.delenv("ASTRA_REPAIR_COOLDOWN_TICK", raising=False)
    monkeypatch.setenv("ASTRA_REPAIR_ABANDON_COOLDOWN", "3")
    ws = _ws(tmp_path)
    c.record_repair_abandon(workspace=ws, filename="exp_demo.py", reason="thrash")
    assert c.repair_abandon_cooled(workspace=ws, filename="exp_demo.py")
    _cycles(ws, 2)
    assert c.repair_abandon_cooled(workspace=ws, filename="exp_demo.py")
    _cycles(ws, 1)
    assert not c.repair_abandon_cooled(workspace=ws, filename="exp_demo.py")


def test_read_only_resolve_does_not_tick(tmp_path, monkeypatch):
    monkeypatch.delenv("ASTRA_REPAIR_COOLDOWN_TICK", raising=False)
    monkeypatch.setenv("ASTRA_REPAIR_ABANDON_COOLDOWN", "2")
    ws = _ws(tmp_path)
    c.record_repair_abandon(workspace=ws, filename="exp_demo.py", reason="thrash")
    for _ in range(5):
        c.resolve_obligation([], workspace=ws, mutate=False)
    assert c.repair_abandon_cooled(workspace=ws, filename="exp_demo.py")


def test_switch_off_keeps_old_time_only_behaviour(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_REPAIR_COOLDOWN_TICK", "0")
    monkeypatch.setenv("ASTRA_REPAIR_ABANDON_COOLDOWN", "2")
    ws = _ws(tmp_path)
    c.record_repair_abandon(workspace=ws, filename="exp_demo.py", reason="thrash")
    _cycles(ws, 5)
    assert c.repair_abandon_cooled(workspace=ws, filename="exp_demo.py")
