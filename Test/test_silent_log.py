"""silent_log.note: one WARN line per site per window, a repeat count, off at ASTRA_SILENT_LOG=0, never raises."""
import importlib
import pytest
import silent_log


class _Rec:
    def __init__(self): self.lines = []
    def warn(self, msg): self.lines.append(msg)


@pytest.fixture
def fresh(monkeypatch):
    mod = importlib.reload(silent_log)
    clock = [1000.0]
    monkeypatch.setattr(mod.time, "monotonic", lambda: clock[0])
    monkeypatch.delenv("ASTRA_SILENT_LOG", raising=False)
    return mod, clock


def _fire(mod, rec, site="m.f", line=7, exc=KeyError("ids")):
    g = {"log": rec, "__name__": "m"}
    code = compile("try:\n    raise EXC\nexcept Exception:\n    NOTE(SITE, LINE)\n", "x", "exec")
    exec(code, {**g, "EXC": exc, "NOTE": mod.note, "SITE": site, "LINE": line})


def test_logs_once_then_counts_repeats(fresh):
    mod, clock = fresh
    rec = _Rec()
    _fire(mod, rec)
    assert rec.lines == ["[SILENT] m.f:7 KeyError: 'ids'"]
    _fire(mod, rec); _fire(mod, rec)
    assert len(rec.lines) == 1
    clock[0] += 61
    _fire(mod, rec)
    assert rec.lines[-1] == "[SILENT] m.f:7 KeyError: 'ids' (+2 repeats in the last 60s)"


def test_sites_are_separate_and_message_truncated(fresh):
    mod, _ = fresh
    rec = _Rec()
    _fire(mod, rec, line=1, exc=ValueError("x" * 500))
    _fire(mod, rec, line=2)
    assert len(rec.lines) == 2
    assert rec.lines[0].endswith("x" * 200 + "...")


def test_switch_off(fresh, monkeypatch):
    mod, _ = fresh
    monkeypatch.setenv("ASTRA_SILENT_LOG", "0")
    rec = _Rec()
    _fire(mod, rec)
    assert rec.lines == []


def test_never_raises(fresh):
    mod, _ = fresh
    class Bad:
        def warn(self, msg): raise RuntimeError("logger down")
    _fire(mod, Bad())          # must not propagate
    mod.note(object(), object(), every="nonsense")   # bad args: still silent
