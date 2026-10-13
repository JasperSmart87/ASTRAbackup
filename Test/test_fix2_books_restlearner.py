"""fix2: the record books reach a reply again; the rest learner's failure speaks."""
import io, logging, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _src(name):
    return io.open(ROOT / name, encoding="utf-8").read()


def test_brain_reads_record_behind_switch():
    s = _src("brain.py")
    assert "pass  # record books" not in s
    i = s.index("ASTRA_BOOK_LOOKUP_RECORD")
    blk = s[i:i + 900]
    assert "_rec.for_chat()" in blk and "[BOOKS]" in blk and "body_block" in blk


def test_record_for_chat_is_callable_and_read_only(tmp_path, monkeypatch):
    import record
    monkeypatch.setattr(record, "_ROOT", str(tmp_path))
    out = record.for_chat()
    assert isinstance(out, str)
    assert list(tmp_path.iterdir()) == []  # it wrote nothing


def test_rest_learner_handler_is_not_silent():
    s = _src("daily_agenda.py")
    i = s.index("resolve_rest_predictions(recovery_memory.recent")
    blk = s[i:i + 400]
    assert "_astra_silent_note('daily_agenda.step.rest_learner'" in blk
    assert "tb=True" in blk
    j = blk.index("except Exception")
    assert "        pass\n" not in blk[j:]


def test_silent_note_short_traceback(caplog):
    import silent_log
    silent_log._SEEN.clear()
    lg = logging.getLogger("fix2test")
    lg.warn = lg.warning
    g = {"log": lg, "__name__": "fix2test"}
    def boom():
        raise ValueError("bad rest row")
    code = compile("try:\n    boom()\nexcept Exception:\n    note('x.y', 1, tb=True)\n", "<t>", "exec")
    with caplog.at_level(logging.WARNING, logger="fix2test"):
        exec(code, dict(g, boom=boom, note=silent_log.note))
    msg = caplog.text
    assert "[SILENT] x.y:1 ValueError: bad rest row" in msg
    assert " at " in msg and "in boom" in msg


def test_silent_note_default_unchanged(caplog):
    import silent_log
    silent_log._SEEN.clear()
    lg = logging.getLogger("fix2test2")
    lg.warn = lg.warning
    code = compile("try:\n    1/0\nexcept Exception:\n    note('a.b', 2)\n", "<t>", "exec")
    with caplog.at_level(logging.WARNING, logger="fix2test2"):
        exec(code, {"log": lg, "__name__": "fix2test2", "note": silent_log.note})
    assert caplog.text.rstrip().endswith("ZeroDivisionError: division by zero")


def test_brain_reads_three_state_behind_switch():
    s = _src("brain.py")
    assert "pass  # body three-state" not in s
    i = s.index("ASTRA_BODY_STATE_RECORD\", \"1\"")
    blk = s[i:i + 1100]
    assert "_ss.for_prompt(" in blk and "[BODY_STATE]" in blk and "body_block" in blk
    assert "log.warning" in blk


def test_self_state_for_prompt_read_only(tmp_path, monkeypatch):
    import self_state
    monkeypatch.setattr(self_state, "_ROOT", str(tmp_path))
    out = self_state.for_prompt(None)
    assert isinstance(out, str)
    assert list(tmp_path.iterdir()) == []
