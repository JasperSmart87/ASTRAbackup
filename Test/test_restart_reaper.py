"""restartbridge batch: mocked processes only -- nothing real is ever signalled."""
import logging, os
from pathlib import Path
import pytest
import restart_reaper as rr

ROOT = r"C:\Astra"


class FakeProc:
    def __init__(self, pid, cmd, exe, ppid=1, dies_on=None, kids=()):
        self.pid, self.info = pid, {"pid": pid, "cmdline": cmd, "exe": exe, "ppid": ppid}
        self.dies_on, self.kids, self.calls, self.alive = dies_on, list(kids), [], True
    def cmdline(self): return self.info["cmdline"]
    def exe(self): return self.info["exe"]
    def parents(self): return []
    def children(self, recursive=False): return self.kids
    def terminate(self):
        self.calls.append("terminate")
        if self.dies_on == "terminate": self.alive = False
    def kill(self):
        self.calls.append("kill")
        if self.dies_on in ("terminate", "kill"): self.alive = False


class FakePs:
    def __init__(self, procs, me=999):
        self.procs = {p.pid: p for p in procs}
        self.me = me
    def process_iter(self, attrs): return [p for p in self.procs.values()]
    def Process(self, pid):
        if pid == self.me: return FakeProc(self.me, ["python", "app.py"], ROOT + r"\x\python.exe")
        if pid not in self.procs: raise LookupError(pid)
        return self.procs[pid]
    def wait_procs(self, procs, timeout):
        return [p for p in procs if not p.alive], [p for p in procs if p.alive]


VENV = ROOT + r"\venv-voice\Scripts\python.exe"
BASE = r"C:\Users\J\Python311\python.exe"


def test_command_line_rules():
    assert rr.is_bridge_cmd([VENV, "-m", "astra_voice", "--run"])
    assert rr.is_bridge_cmd(["python", "-m", "astra_discord"])
    assert not rr.is_bridge_cmd([VENV, "-m", "astra_voice", "--check"])
    assert not rr.is_bridge_cmd(["python", "app.py"])
    assert not rr.is_bridge_cmd(["python", "-m", "chromadb"])


def test_finds_launcher_and_its_base_python_child_never_other_pythons():
    launcher = FakeProc(10, [VENV, "-m", "astra_voice", "--run"], VENV)
    child = FakeProc(11, [BASE, "-m", "astra_voice", "--run"], BASE, ppid=10)
    stranger = FakeProc(12, [BASE, "-m", "astra_discord"], BASE, ppid=500)   # someone else's bridge-looking python
    other = FakeProc(13, [BASE, "train.py"], BASE)
    ps = FakePs([launcher, child, stranger, other])
    found = rr.find_children(ps, root=ROOT, recorded=(), me=999)
    assert sorted(p.pid for p in found["targets"]) == [10, 11]
    assert [p.pid for p in found["skipped"]] == [12]


def test_recorded_pid_anchors_but_needs_bridge_cmdline():
    reused = FakeProc(20, [BASE, "notepad_helper.py"], BASE, ppid=500)   # pid reused by an unrelated python
    bridge = FakeProc(21, [BASE, "-m", "astra_discord"], BASE, ppid=500)
    found = rr.find_children(FakePs([reused, bridge]), root=ROOT, recorded={20, 21}, me=999)
    assert [p.pid for p in found["targets"]] == [21]


def test_never_self():
    me = FakeProc(999, [VENV, "-m", "astra_discord"], VENV)
    assert rr.find_children(FakePs([me]), root=ROOT, recorded=(), me=999)["targets"] == []


def test_graceful_exit_then_no_escalation(caplog):
    p = FakeProc(30, [VENV, "-m", "astra_voice", "--run"], VENV); p.alive = False
    with caplog.at_level(logging.INFO):
        r = rr.reap(logging.getLogger("t"), ps=FakePs([p]), request_stop=lambda: {"requested": True, "pid": 30},
                    wait_s=0, root=ROOT, recorded=())
    assert r["exited"] == [30] and p.calls == []
    assert "[RESTART] reap: graceful stop request sent to pid 30" in caplog.text
    assert "[RESTART] reap: found pid 30" in caplog.text


def test_escalates_terminate_then_kill_and_logs_what_it_killed(caplog):
    stubborn = FakeProc(40, [VENV, "-m", "astra_voice", "--run"], VENV, dies_on="kill")
    soft = FakeProc(41, [VENV, "-m", "astra_discord"], VENV, dies_on="terminate")
    with caplog.at_level(logging.INFO):
        r = rr.reap(logging.getLogger("t"), ps=FakePs([stubborn, soft]), request_stop=lambda: {},
                    wait_s=0, term_wait_s=0, kill_wait_s=0, root=ROOT, recorded=())
    assert r["terminated"] == [41] and r["killed"] == [40] and r["survived"] == []
    assert stubborn.calls == ["terminate", "kill"] and soft.calls == ["terminate"]
    assert "[RESTART] reap: KILLED pid 40." in caplog.text
    assert "not sent (no fresh bridge heartbeat)" in caplog.text


def test_unkillable_is_reported_not_hidden(caplog):
    p = FakeProc(50, [VENV, "-m", "astra_discord"], VENV, dies_on=None)
    r = rr.reap(logging.getLogger("t"), ps=FakePs([p]), request_stop=lambda: {}, wait_s=0,
                term_wait_s=0, kill_wait_s=0, root=ROOT, recorded=())
    assert r["survived"] == [50] and "could NOT stop pid 50" in caplog.text


def test_stop_request_error_still_escalates(caplog):
    def boom(): raise OSError("disk")
    p = FakeProc(60, [VENV, "-m", "astra_discord"], VENV, dies_on="terminate")
    r = rr.reap(logging.getLogger("t"), ps=FakePs([p]), request_stop=boom, wait_s=0, term_wait_s=0,
                kill_wait_s=0, root=ROOT, recorded=())
    assert r["terminated"] == [60] and "graceful stop request failed (OSError" in caplog.text


def test_children_of_bridge_go_with_it():
    ff = FakeProc(71, [r"C:\ffmpeg\ffmpeg.exe", "-i", "x"], r"C:\ffmpeg\ffmpeg.exe", ppid=70, dies_on="terminate")
    b = FakeProc(70, [VENV, "-m", "astra_voice", "--run"], VENV, kids=[ff], dies_on="terminate")
    found = rr.find_children(FakePs([b, ff]), root=ROOT, recorded=(), me=999)
    assert sorted(p.pid for p in found["targets"]) == [70, 71]


def test_app_restart_reaps_before_spawning_and_switch_gates_it():
    src = Path(__file__).resolve().parents[1].joinpath("app.py").read_text(encoding="utf-8")
    block = src[src.index("    if respawn:"):]
    assert block.index("_rr.reap(log)") < block.index("_sp_r.Popen(")
    assert "os.environ.get('ASTRA_RESTART_REAP_CHILDREN', '1') != '0'" in block[:block.index("_rr.reap(log)")]


def test_bridge_single_instance_lock_refuses_second_with_logged_reason(monkeypatch, tmp_path):
    import astra_discord as ad, discord_state as ds
    monkeypatch.setattr(ds, "DIR", str(tmp_path))
    monkeypatch.setenv("ASTRA_DISCORD", "1"); monkeypatch.setenv("ASTRA_DISCORD_TOKEN", "x")
    monkeypatch.setattr(ds, "on", lambda: True)
    monkeypatch.setattr(ad.sys, "argv", ["astra_discord"])
    lines = []
    monkeypatch.setattr(ad, "_log", lines.append)
    held = ad._try_lock()                 # the first bridge
    assert held is not None
    try:
        assert ad.main() == 3
        assert any("another bridge is already running" in l for l in lines)
    finally:
        ad._unlock(held)
